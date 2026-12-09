"""The 200-product sample catalog.

The first 15 products are the original demo catalog (same IDs and names, so existing orders, the cart
and the UI's mock mode still match); they now also have a brand, a product type and stock. The
other 185 are generated deterministically from the product types below: each type is sold by several
brands, so when a product is out of stock there are similar products from other brands to suggest
(catalog_service.find_substitutes). Every 8th generated product is out of stock (stock 0).
"""

# type -> (category, emoji, base price in rupees, name variants, description template)
TYPES: dict[str, tuple[str, str, int, list[str], str]] = {
    "backpack": ("Bags", "🎒", 6799, ["Commuter Backpack", "Hiking Daypack", "Laptop Backpack", "Rolltop Backpack"],
                 "{brand} backpack, {size} L, water-resistant, with a padded laptop sleeve."),
    "packing_cubes": ("Bags", "🧳", 2499, ["Packing Cubes", "Compression Cubes", "Travel Organizer Set"],
                      "Set of {n} zippered {brand} travel cubes in different sizes."),
    "rain_cover": ("Bags", "☔", 1299, ["Backpack Rain Cover", "Pack Cover"],
                   "Waterproof {brand} stretch cover for {size} L backpacks."),
    "duffel": ("Bags", "👜", 5099, ["Weekender Duffel", "Gym Duffel", "Travel Duffel"],
               "{size} L {brand} duffel with a shoe compartment and a shoulder strap."),
    "headphones": ("Electronics", "🎧", 10999, ["Noise-Cancelling Headphones", "Studio Headphones", "Over-Ear Headphones"],
                   "{brand} Bluetooth headphones with {hours}-hour battery life."),
    "earbuds": ("Electronics", "🎧", 6799, ["Wireless Earbuds", "Sport Earbuds", "ANC Earbuds"],
                "True-wireless {brand} earbuds, {hours} h with the charging case, IPX4."),
    "smartwatch": ("Electronics", "⌚", 12699, ["Fitness Watch", "GPS Smartwatch", "Sport Watch"],
                   "{brand} watch with heart-rate monitor, GPS and {days}-day battery."),
    "speaker": ("Electronics", "🔊", 5099, ["Portable Speaker", "Waterproof Speaker", "Mini Speaker"],
                "Portable {brand} Bluetooth speaker, IPX7, {hours}-hour battery."),
    "keyboard": ("Electronics", "⌨️", 8399, ["Mechanical Keyboard", "Low-Profile Keyboard", "Wireless Keyboard"],
                 "{brand} {layout} keyboard with hot-swappable switches."),
    "power_bank": ("Electronics", "🔋", 3399, ["Power Bank", "Slim Power Bank", "Fast-Charge Power Bank"],
                   "{mah} mAh {brand} power bank with USB-C fast charging."),
    "mouse": ("Electronics", "🖱️", 2999, ["Wireless Mouse", "Ergonomic Mouse", "Travel Mouse"],
              "{brand} wireless mouse, {days}-month battery, silent clicks."),
    "charger": ("Electronics", "🔌", 2099, ["USB-C Charger", "GaN Charger", "Dual-Port Charger"],
                "{watts} W {brand} wall charger with USB-C power delivery."),
    "running_shoes": ("Footwear", "👟", 7599, ["Running Shoes", "Trail Runners", "Road Running Shoes"],
                      "Lightweight {brand} running shoes with a cushioned foam sole."),
    "hiking_boots": ("Footwear", "🥾", 10199, ["Hiking Boots", "Waterproof Boots", "Trek Boots"],
                     "Waterproof {brand} leather hiking boots with a grippy sole."),
    "jacket": ("Clothing", "🧥", 5899, ["Denim Jacket", "Rain Jacket", "Puffer Jacket", "Fleece Jacket"],
               "{brand} jacket made from recycled materials."),
    "socks": ("Clothing", "🧦", 1499, ["Hiking Socks (3-pack)", "Wool Socks (3-pack)", "Running Socks (3-pack)"],
              "Three pairs of cushioned {brand} socks."),
    "tshirt": ("Clothing", "👕", 2099, ["Organic T-Shirt", "Performance Tee", "Merino Tee"],
               "Soft {brand} T-shirt, regular fit."),
    "sunglasses": ("Accessories", "🕶️", 3799, ["Polarized Sunglasses", "Sport Sunglasses", "Aviator Sunglasses"],
                   "UV400 {brand} sunglasses with a protective case."),
    "cap": ("Accessories", "🧢", 1899, ["Baseball Cap", "Running Cap", "Trucker Cap"],
            "Adjustable {brand} cap with a breathable panel."),
    "yoga_mat": ("Fitness", "🧘", 2999, ["Yoga Mat", "Travel Yoga Mat", "Cork Yoga Mat"],
                 "{mm} mm non-slip {brand} mat with a carry strap."),
    "dumbbells": ("Fitness", "🏋️", 4199, ["Adjustable Dumbbells", "Hex Dumbbell Pair", "Neoprene Dumbbells"],
                  "{brand} dumbbells, {kg} kg pair."),
    "mug_set": ("Home", "☕", 2299, ["Ceramic Mug Set", "Stoneware Mugs", "Espresso Cup Set"],
                "Set of {n} {brand} mugs, microwave and dishwasher safe."),
    "lamp": ("Home", "💡", 3399, ["Desk Lamp", "LED Reading Lamp", "Bedside Lamp"],
             "Dimmable {brand} LED lamp with a USB charging port."),
    "water_bottle": ("Outdoors", "🧴", 2099, ["Insulated Bottle", "Steel Water Bottle", "Sport Bottle"],
                     "{ml} ml {brand} stainless-steel bottle, cold for 24 h."),
    "tent": ("Outdoors", "⛺", 12699, ["2-Person Tent", "Backpacking Tent", "Dome Tent"],
             "Lightweight {brand} tent, sets up in 5 minutes."),
}

BRANDS = {
    "Bags": ["Trekline", "Voyagr", "PackPeak", "Urbanmile"],
    "Electronics": ["Sonora", "Voltix", "Pulsar", "Keyforge", "Auralis"],
    "Footwear": ["Stride", "Trailhawk", "Kinetic"],
    "Clothing": ["Northwind", "Loomcraft", "Basecamp"],
    "Accessories": ["Solace", "Brimline", "Vantage"],
    "Fitness": ["Zenflow", "IronCore", "Corefit"],
    "Home": ["Hearth & Co", "Lumen", "Nestwell"],
    "Outdoors": ["Summitgear", "Hydra", "Ridgeway"],
}

# The original 15 products, now with brand / type / stock.
ORIGINAL = [
    {"product_id": "P-1001", "name": "Travel Backpack", "brand": "Trekline", "product_type": "backpack", "image": "🎒",
     "price": 6799, "category": "Bags",
     "description": "30 L water-resistant backpack with a padded 16-inch laptop sleeve and a luggage strap."},
    {"product_id": "P-1002", "name": "Wireless Headphones", "brand": "Sonora", "product_type": "headphones",
     "image": "🎧", "price": 10999, "category": "Electronics",
     "description": "Over-ear Bluetooth 5.3 headphones with active noise cancelling and 35-hour battery life."},
    {"product_id": "P-1003", "name": "Running Sneakers", "brand": "Stride", "product_type": "running_shoes",
     "image": "👟", "price": 7599, "category": "Footwear",
     "description": "Lightweight running shoes with a breathable mesh upper and cushioned foam sole."},
    {"product_id": "P-1004", "name": "Smart Fitness Watch", "brand": "Pulsar", "product_type": "smartwatch",
     "image": "⌚", "price": 12699, "category": "Electronics",
     "description": "Fitness watch with heart-rate monitor, built-in GPS, sleep tracking and 7-day battery."},
    {"product_id": "P-1005", "name": "Bluetooth Speaker", "brand": "Sonora", "product_type": "speaker", "image": "🔊",
     "price": 5099, "category": "Electronics",
     "description": "Portable waterproof (IPX7) speaker with 360° sound and 12-hour battery."},
    {"product_id": "P-1006", "name": "Denim Jacket", "brand": "Northwind", "product_type": "jacket", "image": "🧥",
     "price": 5899, "category": "Clothing", "description": "Classic mid-wash denim jacket made from organic cotton."},
    {"product_id": "P-1007", "name": "Polarized Sunglasses", "brand": "Solace", "product_type": "sunglasses",
     "image": "🕶️", "price": 3799, "category": "Accessories",
     "description": "Polarized UV400 sunglasses with a lightweight frame and protective case."},
    {"product_id": "P-1008", "name": "Yoga Mat", "brand": "Zenflow", "product_type": "yoga_mat", "image": "🧘",
     "price": 2999, "category": "Fitness", "description": "6 mm non-slip yoga mat with alignment lines and a carry strap."},
    {"product_id": "P-1009", "name": "Ceramic Mug Set", "brand": "Hearth & Co", "product_type": "mug_set", "image": "☕",
     "price": 2299, "category": "Home", "description": "Set of 4 stoneware mugs, 350 ml each, microwave and dishwasher safe."},
    {"product_id": "P-1010", "name": "Mechanical Keyboard", "brand": "Keyforge", "product_type": "keyboard",
     "image": "⌨️", "price": 8399, "category": "Electronics",
     "description": "Compact 75% wireless mechanical keyboard with hot-swappable switches and RGB backlight."},
    {"product_id": "P-1021", "name": "Insulated Water Bottle", "brand": "Hydra", "product_type": "water_bottle",
     "image": "🧴", "price": 2099, "category": "Outdoors",
     "description": "750 ml stainless-steel bottle that keeps drinks cold for 24 h or hot for 12 h."},
    {"product_id": "P-2210", "name": "Merino Wool Socks (3-pack)", "brand": "Basecamp", "product_type": "socks",
     "image": "🧦", "price": 1499, "category": "Clothing",
     "description": "Soft, odour-resistant merino wool hiking socks, 3 pairs."},
    {"product_id": "P-3001", "name": "Packing Cubes Set", "brand": "Voyagr", "product_type": "packing_cubes",
     "image": "🧳", "price": 2499, "category": "Bags",
     "description": "Set of 4 zippered packing cubes in different sizes with mesh tops."},
    {"product_id": "P-3002", "name": "USB-C Power Bank", "brand": "Voltix", "product_type": "power_bank", "image": "🔋",
     "price": 3399, "category": "Electronics",
     "description": "10,000 mAh power bank with 20 W USB-C fast charging; allowed in airline carry-on bags."},
    {"product_id": "P-3003", "name": "Rain Cover for Backpack", "brand": "PackPeak", "product_type": "rain_cover",
     "image": "☔", "price": 1299, "category": "Bags",
     "description": "Waterproof stretch cover for 20-35 L backpacks that packs into its own pouch."},
]

TOTAL = 200
_MODELS = ["Pro", "Lite", "Plus", "Max", "Air", "Go", "Ultra", "Mini", "Edge"]
_FILL: dict[str, list] = {"size": [20, 25, 30, 35, 40], "n": [3, 4, 6], "hours": [12, 20, 30, 40], "days": [5, 7, 10, 14],
         "layout": ["75%", "TKL", "full-size", "65%"], "mah": [10000, 15000, 20000], "watts": [30, 45, 65, 100],
         "mm": [4, 5, 6, 8], "kg": [2, 5, 10, 12], "ml": [500, 750, 1000]}


def _price(base: int, i: int) -> int:
    """Spread prices around the type's base price: 70%..135%, on Indian price points ending in 9
    (₹849, ₹2,499; to the nearest ₹100 from ₹1,000)."""
    p = base * (0.70 + ((i * 37) % 66) / 100)
    return int(round(p / 100)) * 100 - 1 if p >= 1000 else int(round(p / 10)) * 10 - 1


def build_catalog() -> list[dict]:
    rows = [{**p, "stock": 40 + (i * 7) % 60} for i, p in enumerate(ORIGINAL)]  # originals: all in stock
    names = {p["name"] for p in rows}
    types = list(TYPES)
    i = 0
    while len(rows) < TOTAL:
        ptype = types[i % len(types)]
        category, emoji, base, variants, desc = TYPES[ptype]
        brands = BRANDS[category]
        round_ = i // len(types)
        brand = brands[(i + round_) % len(brands)]
        variant = variants[round_ % len(variants)]
        name = f"{brand} {variant}"
        for model in _MODELS:  # same brand + variant again: give it a model name
            if name not in names:
                break
            name = f"{brand} {variant} {model}"
        names.add(name)
        fill = {k: v[(i + round_) % len(v)] for k, v in _FILL.items()}
        n = len(rows) - len(ORIGINAL)  # 0..184
        rows.append({
            "product_id": f"P-{4001 + n}", "name": name, "brand": brand, "product_type": ptype, "image": emoji,
            "price": _price(base, i), "category": category, "description": desc.format(brand=brand, **fill),
            "stock": 0 if n % 8 == 5 else 5 + (n * 13) % 80,
        })
        i += 1
    return rows


CATALOG = build_catalog()
