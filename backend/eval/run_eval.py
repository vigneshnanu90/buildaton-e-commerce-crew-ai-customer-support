"""Evaluate the FAQ RAG on a labelled question set and save the scores.

    cd backend
    .venv\\Scripts\\python -m eval.run_eval                  # retrieval: hit@1, hit@3, MRR, verdicts
    .venv\\Scripts\\python -m eval.run_eval --faithfulness   # + real agent answers scored with RAGAS

Retrieval compares four rankings on the same index: dense (vectors only), BM25 (keywords only),
hybrid_rrf (both, Reciprocal Rank Fusion) and hybrid (cosine + weighted BM25 score; the app's default). The faithfulness part sends each
question to the real CrewAI agents (POST /api/chat code path) and scores the reply against the FAQs
the Support Agent retrieved, with RAGAS Faithfulness (share of the reply's claims the context
supports). It needs OPENAI_API_KEY and `pip install -r requirements-eval.txt`.

Runs on a fresh copy of the sample data in a temp folder; backend/data is never touched.
Results: eval/results/retrieval.json, eval/results/faithfulness.json and eval/RESULTS.md.
"""

import argparse
import asyncio
import json
import math
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EVAL_DIR.parent
RESULTS_DIR = EVAL_DIR / "results"
MODES = ("dense", "bm25", "hybrid_rrf", "hybrid")
TYPES = ("paraphrase", "keyword")
_EMBED_CACHE: dict[str, list[list[float]]] = {}  # query embeddings, reused across runs in one process


def setup(embeddings: str | None) -> Path:
    """Point the app at a fresh copy of the sample data (must run before app modules are used)."""
    data = Path(tempfile.mkdtemp(prefix="nova-eval-"))
    os.environ.update({"DATA_DIR": str(data), "GMAIL_USER": "", "GMAIL_APP_PASSWORD": "", "CHAT_ENGINE": "agents"})
    if embeddings:
        os.environ["RAG_EMBEDDINGS"] = embeddings
    sys.path.insert(0, str(BACKEND_DIR))
    from app.config import get_settings
    get_settings.cache_clear()
    from app import seed
    seed.ensure_data(reset=True)
    return data


def load_questions() -> list[dict]:
    return json.loads((EVAL_DIR / "faq_questions.json").read_text(encoding="utf-8"))["questions"]


# ---- retrieval ------------------------------------------------------------------------------------

def rank_of(expected: str, ids: list[str]) -> int | None:
    return ids.index(expected) + 1 if expected in ids else None


def summarize(rows: list[dict], mode: str) -> dict:
    """hit@1, hit@3 and MRR@10 over answerable questions; verdict accuracy for dense/hybrid."""
    answerable = [r for r in rows if r["expected"]]
    ranks = [r[mode]["rank"] for r in answerable]
    out = {
        "n": len(answerable),
        "hit@1": round(sum(r == 1 for r in ranks) / len(ranks), 3),
        "hit@3": round(sum(r is not None and r <= 3 for r in ranks) / len(ranks), 3),
        "mrr@10": round(sum(1 / r for r in ranks if r) / len(ranks), 3),
    }
    if mode != "bm25":
        # strong verdict on the right FAQ = the agent answers from it; no_answer: must NOT be strong
        out["strong_and_correct"] = round(
            sum(r[mode]["verdict"] == "strong" and r[mode]["rank"] == 1 for r in answerable) / len(answerable), 3)
        # the right FAQ is the top match and is handed to the agent (verdict strong or weak, not "none")
        out["shown_and_correct"] = round(
            sum(r[mode]["verdict"] != "none" and r[mode]["rank"] == 1 for r in answerable) / len(answerable), 3)
        no_answer = [r for r in rows if not r["expected"]]
        if no_answer:
            out["no_answer_rejected"] = round(sum(r[mode]["verdict"] != "strong" for r in no_answer) / len(no_answer), 3)
            out["n_no_answer"] = len(no_answer)
    return out


def retrieval_eval(questions: list[dict]) -> dict:
    from app.config import get_settings
    from app.services import faq_service

    store = faq_service._store()
    embedder = store.embedder
    embed = embedder.embed

    def cached_embed(texts: list[str]) -> list[list[float]]:  # one embedding call per question
        key = f"{embedder.name}\n" + "\n".join(texts)
        if key not in _EMBED_CACHE:
            _EMBED_CACHE[key] = embed(texts)
        return _EMBED_CACHE[key]
    store.embedder = type("Cached", (), {"embed": staticmethod(cached_embed), "name": embedder.name})()


    rows = []
    for item in questions:
        row = {"q": item["q"], "expected": item["expected"], "type": item["type"]}
        for mode in MODES:
            if mode == "bm25":
                ids, top_score = store._bm25.rank(item["q"], limit=10), None
            else:
                hits = store.search(item["q"], k=10, mode=mode)
                ids, top_score = [f.id for f in hits], (hits[0].score if hits else None)
                label = faq_service.verdict(item["q"], hits[:3], embedder, hybrid=mode != "dense")[0]
            row[mode] = {"top": ids[:3], "rank": rank_of(item["expected"], ids) if item["expected"] else None,
                         "top_score": top_score, "verdict": label if mode != "bm25" else None}
        rows.append(row)
    store.embedder = embedder

    summary = {mode: {"all": summarize(rows, mode),
                      **{t: summarize([r for r in rows if r["type"] in (t, "no_answer")], mode) for t in TYPES}}
               for mode in MODES}
    s = get_settings()
    return {"embedder": embedder.name, "thresholds": {"strong": embedder.strong_match, "weak": embedder.weak_match},
            "rrf_k": s.rag_rrf_k, "bm25_weight": s.rag_bm25_weight, "questions": len(rows),
            "summary": summary, "rows": rows}


# ---- faithfulness (RAGAS) -------------------------------------------------------------------------

async def faithfulness_eval(questions: list[dict], limit: int | None) -> dict:
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.metrics.collections import Faithfulness

    from app.agents.runner import run_chat
    from app.config import get_settings
    from app.schemas.chat import ChatRequest

    s = get_settings()
    if not s.openai_api_key:
        raise SystemExit("--faithfulness needs OPENAI_API_KEY (backend/.env)")
    client = AsyncOpenAI(api_key=s.openai_api_key, base_url=s.openai_base_url or None)
    metric = Faithfulness(llm=llm_factory(s.openai_model, client=client))

    rows = []
    for i, item in enumerate(questions[:limit] if limit else questions):
        started = time.perf_counter()
        res = await run_chat(ChatRequest(conversation_id=f"eval-{i}", message=item["q"]))
        kinds = {a.type for a in res.attachments}
        faq = next((a for a in res.attachments if a.type == "faq"), None)
        contexts = [f"Question: {f.question}\nAnswer: {f.answer}" for f in faq.faqs] if faq else []
        outcome = ("escalated" if "escalation_form" in kinds or "escalation_ticket" in kinds
                   else "general_knowledge" if "knowledge_saved" in kinds
                   else "faq" if faq and faq.used else "faq_related" if faq else "no_retrieval")
        score = None
        if contexts and outcome == "faq":
            result = await metric.ascore(user_input=item["q"], response=res.reply, retrieved_contexts=contexts)
            score = None if result.value is None or math.isnan(result.value) else round(float(result.value), 3)
        rows.append({"q": item["q"], "expected": item["expected"], "type": item["type"], "route": res.route,
                     "agent": res.agent, "outcome": outcome, "retrieved": [f.id for f in faq.faqs] if faq else [],
                     "reply": res.reply, "faithfulness": score, "seconds": round(time.perf_counter() - started, 1)})
        print(f"  [{i + 1}] {outcome:<17} faithfulness={score}  {item['q']}")

    scored = [r["faithfulness"] for r in rows if r["faithfulness"] is not None]
    answerable = [r for r in rows if r["expected"]]
    no_answer = [r for r in rows if not r["expected"]]
    return {
        "model": s.openai_model, "questions": len(rows),
        "faithfulness_mean": round(sum(scored) / len(scored), 3) if scored else None,
        "faithfulness_n": len(scored),
        "fully_faithful": sum(x == 1.0 for x in scored),
        "answerable_from_faq": sum(r["outcome"] == "faq" for r in answerable),
        "answerable_retrieved_expected": sum(r["expected"] in r["retrieved"] for r in answerable),
        "n_answerable": len(answerable),
        "no_answer_outcomes": {o: sum(r["outcome"] == o for r in no_answer) for o in {r["outcome"] for r in no_answer}},
        "n_no_answer": len(no_answer),
        "rows": rows,
    }


# ---- report ---------------------------------------------------------------------------------------

def pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


SET_NOTE = ("**How the set was made:** the developer wrote each question and picked the FAQ that answers it by reading the FAQ documents; paraphrases deliberately avoid the FAQ's own words. It was written for this project and is not held out from development, so the retrieval settings may suit it better than new questions; these scores are on this set, not a general guarantee.")


def write_markdown(retrieval: dict, faith: dict | None, settings_note: str) -> None:
    L = ["# FAQ RAG evaluation", "",
         f"Run: **{datetime.now(UTC):%Y-%m-%d %H:%M} UTC** · {settings_note}", "",
         "Generated by `python -m eval.run_eval` from the labelled set in "
         "[faq_questions.json](faq_questions.json). Raw results: [results/](results/).", "",
         SET_NOTE, "",
         "## Retrieval", "",
         f"Embeddings `{retrieval['embedder']}` (strong match ≥ {retrieval['thresholds']['strong']}, related ≥ "
         f"{retrieval['thresholds']['weak']}); hybrid BM25 weight = {retrieval['bm25_weight']}, hybrid_rrf k = {retrieval['rrf_k']}. "
         f"{retrieval['questions']} questions: "
         f"{sum(r['type'] == 'paraphrase' for r in retrieval['rows'])} paraphrases, "
         f"{sum(r['type'] == 'keyword' for r in retrieval['rows'])} exact-term (keyword) questions, "
         f"{sum(r['type'] == 'no_answer' for r in retrieval['rows'])} questions the knowledge base can't answer.", "",
         "- **hit@k**: the right FAQ is in the top k. The Support Agent gets the top 3 (`RAG_TOP_K`).",
         "- **MRR@10**: mean of 1 / rank of the right FAQ (0 if not in the top 10).",
         "- **strong + correct**: the top FAQ is the right one *and* scores as a strong match, so the agent answers from it.",
         "- **shown + correct**: the top FAQ is the right one and is passed to the agent at all (verdict strong or related, not 'none'); with a related verdict the agent checks whether it answers the question.",
         "- **no-answer rejected**: for questions the knowledge base can't answer, no FAQ is claimed as a strong match.", "",
         "| Ranking | Questions | hit@1 | hit@3 | MRR@10 | strong + correct | shown + correct | no-answer rejected |",
         "|---|---|---|---|---|---|---|---|"]
    for mode in MODES:
        for part in ("all", *TYPES):
            m = retrieval["summary"][mode][part]
            label = f"**{mode}**" if part == "all" else f"{mode} · {part}"
            L.append(f"| {label} | {m['n']} | {pct(m['hit@1'])} | {pct(m['hit@3'])} | {m['mrr@10']:.3f} | "
                     f"{pct(m.get('strong_and_correct'))} | {pct(m.get('shown_and_correct'))} | {pct(m.get('no_answer_rejected'))} |")
    L.append("")
    misses = [r for r in retrieval["rows"] if r["expected"] and r["hybrid"]["rank"] != 1]
    L += ["### Answerable questions where the hybrid ranking misses the top spot", ""]
    if not misses:
        L.append("None.")
    else:
        L += ["| Question | Expected | Dense rank | BM25 rank | Hybrid rank | Hybrid top 3 |", "|---|---|---|---|---|---|"]
        for r in misses:
            L.append(f"| {r['q']} | {r['expected']} | {r['dense']['rank'] or '>10'} | {r['bm25']['rank'] or '>10'} | "
                     f"{r['hybrid']['rank'] or '>10'} | {', '.join(r['hybrid']['top'])} |")
    L.append("")
    if faith:
        L += ["## Answer faithfulness (RAGAS)", "",
              f"Each question was sent to the real CrewAI agents on OpenAI `{faith['model']}`; replies answered from "
              "the FAQs were scored with RAGAS `Faithfulness` against the FAQs the Support Agent retrieved "
              "(1.0 = every claim in the reply is supported by them).", "",
              "| Measure | Result |", "|---|---|",
              f"| Mean faithfulness | **{faith['faithfulness_mean']}** over {faith['faithfulness_n']} FAQ-based replies |",
              f"| Fully faithful replies (1.0) | {faith['fully_faithful']} / {faith['faithfulness_n']} |",
              f"| Answerable questions answered from the FAQs | {faith['answerable_from_faq']} / {faith['n_answerable']} |",
              f"| Answerable questions where the agent retrieved the right FAQ | {faith['answerable_retrieved_expected']} / {faith['n_answerable']} |",
              f"| Questions the FAQs can't answer: what the agent did | "
              f"{', '.join(f'{k} {v}' for k, v in sorted(faith['no_answer_outcomes'].items()))} (of {faith['n_no_answer']}) |", "",
              "Outcomes: `faq` answered from a retrieved FAQ · `general_knowledge` answered from general shopping knowledge "
              "and saved as a learned FAQ · `escalated` showed the human-support form · `faq_related` FAQs shown as related "
              "only · `no_retrieval` the Support Agent didn't search.", ""]
        low = [r for r in faith["rows"] if r["faithfulness"] is not None and r["faithfulness"] < 1.0]
        L += ["### Replies with unsupported claims (faithfulness < 1.0)", ""]
        if not low:
            L.append("None.")
        else:
            L += ["| Question | Faithfulness | Reply |", "|---|---|---|"]
            for r in low:
                L.append(f"| {r['q']} | {r['faithfulness']} | {r['reply'].replace('|', '/').replace(chr(10), ' ')} |")
        L.append("")
    (EVAL_DIR / "RESULTS.md").write_text("\n".join(L), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--faithfulness", action="store_true", help="also score real agent replies with RAGAS")
    parser.add_argument("--limit", type=int, help="faithfulness: only the first N questions")
    parser.add_argument("--embeddings", choices=["openai", "hash"], help="override RAG_EMBEDDINGS")
    args = parser.parse_args()

    data = setup(args.embeddings)
    from app.config import get_settings
    s = get_settings()
    print(f"Data: {data}")
    questions = load_questions()
    RESULTS_DIR.mkdir(exist_ok=True)

    retrieval = retrieval_eval(questions)
    (RESULTS_DIR / "retrieval.json").write_text(json.dumps(retrieval, indent=2, ensure_ascii=False), encoding="utf-8")
    for mode in MODES:
        m = retrieval["summary"][mode]["all"]
        print(f"{mode:>6}: hit@1 {pct(m['hit@1'])}  hit@3 {pct(m['hit@3'])}  MRR@10 {m['mrr@10']:.3f}"
              + (f"  strong+correct {pct(m['strong_and_correct'])}  shown+correct {pct(m['shown_and_correct'])}  no-answer rejected {pct(m['no_answer_rejected'])}"
                 if mode != "bm25" else ""))

    faith = None
    faith_path = RESULTS_DIR / "faithfulness.json"
    if args.faithfulness:
        faith = asyncio.run(faithfulness_eval(questions, args.limit))
        faith_path.write_text(json.dumps(faith, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"faithfulness: mean {faith['faithfulness_mean']} over {faith['faithfulness_n']} replies")
    elif faith_path.exists():  # keep the last faithfulness run in the report
        faith = json.loads(faith_path.read_text(encoding="utf-8"))
    note = f"chat model `{s.openai_model}` · retrieval used by the app: `{s.rag_retrieval}`"
    write_markdown(retrieval, faith, note)
    print(f"Wrote {EVAL_DIR / 'RESULTS.md'}")


if __name__ == "__main__":
    main()
