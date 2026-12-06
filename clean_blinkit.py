"""
Blinkit dataset cleaning -> star schema CSVs for Power BI.

Usage:  python clean_blinkit.py <raw_folder> <output_folder>
Raw folder must contain the Kaggle CSVs plus Category_Icons.xlsx and Rating_Icon.xlsx.
"""
import sys
from pathlib import Path
import pandas as pd

RAW = Path(sys.argv[1] if len(sys.argv) > 1 else "/mnt/user-data/uploads")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/mnt/user-data/outputs/blinkit_clean")
OUT.mkdir(parents=True, exist_ok=True)

# ---------- load ----------
orders = pd.read_csv(RAW / "blinkit_orders.csv",
                     parse_dates=["order_date", "promised_delivery_time", "actual_delivery_time"])
items = pd.read_csv(RAW / "blinkit_order_items.csv")
deliv = pd.read_csv(RAW / "blinkit_delivery_performance.csv")
cust = pd.read_csv(RAW / "blinkit_customers.csv", parse_dates=["registration_date"])
prod = pd.read_csv(RAW / "blinkit_products.csv")
fb = pd.read_csv(RAW / "blinkit_customer_feedback.csv", parse_dates=["feedback_date"])
inv = pd.read_csv(RAW / "blinkit_inventory.csv")
mkt = pd.read_csv(RAW / "blinkit_marketing_performance.csv", parse_dates=["date"])
cat_icons = pd.read_excel(RAW / "Category_Icons.xlsx")
rating_icons = pd.read_excel(RAW / "Rating_Icon.xlsx")

# ---------- fact_orders ----------
# 1 order = 1 item line in this dataset, so items merge 1:1.
assert items.order_id.is_unique and orders.order_id.is_unique
f = orders.merge(items, on="order_id", how="left", validate="1:1")
f = f.merge(deliv[["order_id", "delivery_time_minutes", "distance_km", "reasons_if_delayed"]],
            on="order_id", how="left", validate="1:1")

f = f.rename(columns={
    "order_date": "order_datetime",
    "promised_delivery_time": "promised_datetime",
    "actual_delivery_time": "actual_datetime",
    "order_total": "billed_total",                 # NOT equal to qty * unit_price (see README)
    "delivery_time_minutes": "delay_minutes",      # = actual - promised (verified); negative = early
    "reasons_if_delayed": "delay_reason",
})
f["order_date"] = f.order_datetime.dt.normalize()
f["order_hour"] = f.order_datetime.dt.hour
f["line_revenue"] = (f.quantity * f.unit_price).round(2)   # revenue used in the dashboard
f["is_delayed"] = (f.delivery_status != "On Time").astype(int)
# Raw data logs "Traffic" even on 1,568 On Time orders; keep a reason only for genuinely delayed orders.
f["delay_reason"] = f.delay_reason.where(f.is_delayed == 1, "Not delayed").fillna("Not recorded")
f["delivery_status_sort"] = f.delivery_status.map(
    {"On Time": 1, "Slightly Delayed": 2, "Significantly Delayed": 3})

# New vs repeat is derived from actual order history, not registration_date.
f = f.sort_values(["customer_id", "order_datetime"])
f["customer_order_number"] = f.groupby("customer_id").cumcount() + 1
f["customer_type"] = f.customer_order_number.map(lambda n: "New" if n == 1 else "Repeat")
f = f.sort_values("order_datetime")

# store_id / delivery_partner_id are unique per order (5,000 distinct) -> no analytical value.
fact_orders = f[[
    "order_id", "customer_id", "product_id", "order_date", "order_datetime", "order_hour",
    "promised_datetime", "actual_datetime", "delay_minutes", "is_delayed", "delivery_status",
    "delivery_status_sort", "delay_reason", "distance_km", "payment_method",
    "quantity", "unit_price", "line_revenue", "billed_total",
    "customer_order_number", "customer_type",
]]
fact_orders.to_csv(OUT / "fact_orders.csv", index=False)

# ---------- dim_customers ----------
agg = f.groupby("customer_id").agg(
    first_order_date=("order_date", "min"),
    last_order_date=("order_date", "max"),
    orders_count=("order_id", "count"),
    lifetime_revenue=("line_revenue", "sum"),
).reset_index()
dc = cust.merge(agg, on="customer_id", how="left")
dc["orders_count"] = dc.orders_count.fillna(0).astype(int)
dc["lifetime_revenue"] = dc.lifetime_revenue.fillna(0).round(2)
dc["is_repeat_customer"] = (dc.orders_count > 1).astype(int)
dc["has_ordered"] = (dc.orders_count > 0).astype(int)
# registration_date is later than first order for ~half of customers -> flag it, don't trust it
dc["registered_after_first_order"] = (dc.registration_date > dc.first_order_date).astype(int)
# Dropped: email, phone, address (PII, not needed); total_orders, avg_order_value (contradict orders table)
dim_customers = dc[[
    "customer_id", "customer_name", "area", "pincode", "customer_segment", "registration_date",
    "first_order_date", "last_order_date", "orders_count", "lifetime_revenue",
    "has_ordered", "is_repeat_customer", "registered_after_first_order",
]]
dim_customers.to_csv(OUT / "dim_customers.csv", index=False)

# ---------- dim_products ----------
dp = prod.merge(cat_icons.rename(columns={"category": "category", "Img": "category_icon_url"}),
                on="category", how="left", validate="m:1")
dp["discount_pct"] = ((1 - dp.price / dp.mrp) * 100).round(1)
dim_products = dp[["product_id", "product_name", "category", "brand", "price", "mrp", "discount_pct",
                   "margin_percentage", "shelf_life_days", "min_stock_level", "max_stock_level",
                   "category_icon_url"]]
dim_products.to_csv(OUT / "dim_products.csv", index=False)

# ---------- fact_feedback ----------
ff = fb.merge(rating_icons.rename(columns={"Rating": "rating", "Emoji": "rating_emoji_url",
                                           "Star": "rating_stars"}),
              on="rating", how="left", validate="m:1")
fact_feedback = ff[["feedback_id", "order_id", "customer_id", "feedback_date", "rating",
                    "rating_stars", "rating_emoji_url", "sentiment", "feedback_category",
                    "feedback_text"]]
fact_feedback.to_csv(OUT / "fact_feedback.csv", index=False)

# ---------- fact_inventory ----------
# Daily file only. blinkit_inventoryNew.csv is dropped: 12.5K duplicate product-month rows and
# totals that do not reconcile with the daily file.
inv["date"] = pd.to_datetime(inv["date"], format="%d-%m-%Y")
inv["damaged_exceeds_received"] = (inv.damaged_stock > inv.stock_received).astype(int)
fact_inventory = inv[["product_id", "date", "stock_received", "damaged_stock",
                      "damaged_exceeds_received"]].sort_values(["date", "product_id"])
fact_inventory.to_csv(OUT / "fact_inventory.csv", index=False)

# ---------- fact_marketing ----------
m = mkt.rename(columns={"roas": "roas_reported", "target_audience": "target_audience"}).copy()
m["roas_calculated"] = (m.revenue_generated / m.spend).round(2)   # reported roas does not match
m["ctr_pct"] = (m.clicks / m.impressions * 100).round(2)
m["conversion_rate_pct"] = (m.conversions / m.clicks.where(m.clicks > 0) * 100).round(2)
m["cost_per_conversion"] = (m.spend / m.conversions.where(m.conversions > 0)).round(2)
m["profit"] = (m.revenue_generated - m.spend).round(2)
fact_marketing = m[["campaign_id", "campaign_name", "date", "target_audience", "channel",
                    "impressions", "clicks", "conversions", "spend", "revenue_generated",
                    "roas_reported", "roas_calculated", "ctr_pct", "conversion_rate_pct",
                    "cost_per_conversion", "profit"]]
fact_marketing.to_csv(OUT / "fact_marketing.csv", index=False)

# ---------- dim_date ----------
start, end = pd.Timestamp("2023-03-01"), pd.Timestamp("2024-11-30")
d = pd.DataFrame({"date": pd.date_range(start, end, freq="D")})
d["year"] = d.date.dt.year
d["month_num"] = d.date.dt.month
d["month_name"] = d.date.dt.strftime("%b")
d["year_month"] = d.date.dt.strftime("%Y-%m")
d["month_label"] = d.date.dt.strftime("%b %Y")
d["quarter"] = "Q" + d.date.dt.quarter.astype(str)
d["day_of_week"] = d.date.dt.day_name()
d["day_of_week_num"] = d.date.dt.dayofweek + 1
d["is_weekend"] = (d.day_of_week_num >= 6).astype(int)
# Data starts 16 Mar 2023 and ends 4/5 Nov 2024 -> those two months are partial.
d["is_partial_month"] = d.year_month.isin(["2023-03", "2024-11"]).astype(int)
d.to_csv(OUT / "dim_date.csv", index=False)

# ---------- small lookup tables ----------
cat_icons.rename(columns={"Img": "category_icon_url"}).to_csv(OUT / "dim_category_icons.csv", index=False)
rating_icons.rename(columns={"Rating": "rating", "Emoji": "rating_emoji_url", "Star": "rating_stars"}
                    ).to_csv(OUT / "dim_rating.csv", index=False)

# ---------- validation ----------
print("fact_orders", fact_orders.shape, "| order_ids unique:", fact_orders.order_id.is_unique)
print("orders w/o customer:", (~fact_orders.customer_id.isin(dim_customers.customer_id)).sum())
print("orders w/o product:", (~fact_orders.product_id.isin(dim_products.product_id)).sum())
print("feedback w/o order:", (~fact_feedback.order_id.isin(fact_orders.order_id)).sum())
print("inventory w/o product:", (~fact_inventory.product_id.isin(dim_products.product_id)).sum())
print("orders outside dim_date:", (~fact_orders.order_date.isin(d.date)).sum())
print("line_revenue total:", round(fact_orders.line_revenue.sum(), 2),
      "| billed_total:", round(fact_orders.billed_total.sum(), 2))
print("repeat-order share:", round((fact_orders.customer_type == "Repeat").mean() * 100, 1), "%")
print("customers who ordered:", dim_customers.has_ordered.sum(), "of", len(dim_customers))
print("overall ROAS (calc):", round(fact_marketing.revenue_generated.sum() / fact_marketing.spend.sum(), 2))
