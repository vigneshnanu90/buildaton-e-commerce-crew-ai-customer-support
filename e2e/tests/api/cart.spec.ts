import { expect, test } from "@playwright/test";
import { cartRows, readSheet, resetData } from "../../helpers/data";
import { tc } from "../../helpers/tc";

test.beforeEach(() => resetData());

tc("API-CART-01", "Get the cart with items and subtotal", {
  type: "positive", req: ["REQ-API", "REQ-CART"],
  expected: "200; 2 sample items (water bottle x1, socks x2), subtotal ₹5,097 (INR)",
}, async ({ request }) => {
  const cart = await (await request.get("/api/cart")).json();
  expect(cart.items.map((i: { product_id: string }) => i.product_id)).toEqual(["P-1021", "P-2210"]);
  expect(cart).toMatchObject({ subtotal: 5097, currency: "INR" });
});

tc("API-CART-02", "Add a new product: a row is APPENDED to cart.xlsx and logged", {
  type: "positive", req: ["REQ-API", "REQ-CART"],
  expected: "201; cart sheet grows by one row at the end with the product; cart_log gets an 'add' row",
}, async ({ request }) => {
  const before = await cartRows();
  const res = await request.post("/api/cart/items", { data: { product_id: "P-3001", quantity: 2 } });
  expect(res.status()).toBe(201);
  const cart = await res.json();
  expect(cart.subtotal).toBe(10095); // ₹5,097 + 2 x ₹2,499
  const after = await cartRows();
  expect(after).toHaveLength(before.length + 1);
  expect(after.at(-1)).toMatchObject({ product_id: "P-3001", name: "Packing Cubes Set", quantity: 2 });
  expect((await readSheet("cart.xlsx", "cart_log")).at(-1)).toMatchObject({ action: "add", product_id: "P-3001", quantity: 2 });
});

tc("API-CART-03", "Add a product already in the cart raises its quantity instead of a duplicate row", {
  type: "edge", req: ["REQ-API", "REQ-CART"],
  expected: "Water bottle quantity 1 -> 3, still 2 rows in the cart sheet; the change is logged",
}, async ({ request }) => {
  const cart = await (await request.post("/api/cart/items", { data: { product_id: "P-1021", quantity: 2 } })).json();
  expect(cart.items.find((i: { product_id: string }) => i.product_id === "P-1021").quantity).toBe(3);
  expect(await cartRows()).toHaveLength(2);
  expect((await readSheet("cart.xlsx", "cart_log")).at(-1)).toMatchObject({ action: "add", product_id: "P-1021" });
});

tc("API-CART-04", "Add an unknown product is rejected and nothing is written", {
  type: "negative", req: ["REQ-API", "REQ-CART"],
  expected: "404 'Product P-0000 not found'; cart sheet unchanged",
}, async ({ request }) => {
  const res = await request.post("/api/cart/items", { data: { product_id: "P-0000" } });
  expect(res.status()).toBe(404);
  expect(await cartRows()).toHaveLength(2);
});

tc("API-CART-05", "Invalid quantities are validation errors", {
  type: "negative", req: ["REQ-API", "REQ-CART"],
  expected: "422 for add quantity 0 or 100, for a non-number, and for PUT quantity -1 or 100",
}, async ({ request }) => {
  for (const quantity of [0, 100, "two"]) {
    expect((await request.post("/api/cart/items", { data: { product_id: "P-3001", quantity } })).status()).toBe(422);
  }
  for (const quantity of [-1, 100]) {
    expect((await request.put("/api/cart/items/ci_1", { data: { quantity } })).status()).toBe(422);
  }
});

tc("API-CART-06", "Change an item's quantity (PUT)", {
  type: "positive", req: ["REQ-API", "REQ-CART"],
  expected: "200; socks quantity 2 -> 5 in the response and in cart.xlsx; subtotal 114.50",
}, async ({ request }) => {
  const cart = await (await request.put("/api/cart/items/ci_2", { data: { quantity: 5 } })).json();
  expect(cart.subtotal).toBe(9594); // ₹2,099 + 5 x ₹1,499
  expect((await cartRows()).find((r) => r.item_id === "ci_2")?.quantity).toBe(5);
});

tc("API-CART-07", "Setting quantity to 0 removes the item's row", {
  type: "edge", req: ["REQ-API", "REQ-CART"],
  expected: "PUT quantity 0 deletes the row; cart_log records 'remove'",
}, async ({ request }) => {
  const cart = await (await request.put("/api/cart/items/ci_1", { data: { quantity: 0 } })).json();
  expect(cart.items.map((i: { item_id: string }) => i.item_id)).toEqual(["ci_2"]);
  expect((await cartRows()).some((r) => r.item_id === "ci_1")).toBe(false);
  expect((await readSheet("cart.xlsx", "cart_log")).at(-1)).toMatchObject({ action: "remove", item_id: "ci_1" });
});

tc("API-CART-08", "Remove an item (DELETE): its row is deleted from cart.xlsx", {
  type: "positive", req: ["REQ-API", "REQ-CART"],
  expected: "200; socks row gone from the cart sheet; history kept in cart_log",
}, async ({ request }) => {
  const res = await request.delete("/api/cart/items/ci_2");
  expect(res.status()).toBe(200);
  expect((await cartRows()).map((r) => r.item_id)).toEqual(["ci_1"]);
  expect((await readSheet("cart.xlsx", "cart_log")).at(-1)).toMatchObject({ action: "remove", product_id: "P-2210" });
});

tc("API-CART-09", "Update or remove an item that isn't in the cart returns 404", {
  type: "negative", req: ["REQ-API", "REQ-CART"],
  expected: "404 for PUT and DELETE on ci_missing",
}, async ({ request }) => {
  expect((await request.put("/api/cart/items/ci_missing", { data: { quantity: 1 } })).status()).toBe(404);
  expect((await request.delete("/api/cart/items/ci_missing")).status()).toBe(404);
});

tc("API-CART-10", "Empty the cart; emptying an empty cart is harmless", {
  type: "edge", req: ["REQ-API", "REQ-CART"],
  expected: "DELETE /api/cart -> 0 items, subtotal 0, cart sheet has no rows; a second call also returns 200 and logs nothing new",
}, async ({ request }) => {
  const cart = await (await request.delete("/api/cart")).json();
  expect(cart).toMatchObject({ items: [], subtotal: 0 });
  expect(await cartRows()).toHaveLength(0);
  const logLength = (await readSheet("cart.xlsx", "cart_log")).length;
  expect((await request.delete("/api/cart")).status()).toBe(200);
  expect(await readSheet("cart.xlsx", "cart_log")).toHaveLength(logLength);
});

tc("API-CART-11", "Catalog lists the products that can be added", {
  type: "positive", req: ["REQ-API", "REQ-CART", "REQ-CATALOG"],
  expected: "200; 200 products with id, name, brand, price, category, description and stock",
}, async ({ request }) => {
  const products = await (await request.get("/api/catalog")).json();
  expect(products).toHaveLength(200);
  for (const p of products) expect(p).toMatchObject({
    product_id: expect.stringMatching(/^P-\d{4}$/), price: expect.any(Number), description: expect.any(String),
    brand: expect.any(String), stock: expect.any(Number), in_stock: expect.any(Boolean),
  });
});
