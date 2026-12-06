# Blinkit dashboard: cleaned data (star schema)

Source: Kaggle "Blinkit Sales Dataset" (akxiit). The data is **synthetic**. State this in your project README.
Rebuild everything with: `python clean_blinkit.py <raw_folder> <output_folder>`

## Tables
| File | Rows | Role |
|---|---|---|
| fact_orders | 5,000 | One row per order (orders + order_items + delivery_performance merged 1:1) |
| fact_feedback | 5,000 | One row per order feedback |
| fact_inventory | 75,172 | Daily stock received / damaged per product |
| fact_marketing | 5,400 | Daily campaign performance |
| dim_customers | 2,500 | Customer attributes + order stats computed from orders |
| dim_products | 268 | Product, category, brand, price, margin, category icon URL |
| dim_date | 639 | Calendar, 2023-03-01 to 2024-11-30 |
| dim_category_icons, dim_rating | 11 / 5 | Icon URLs for visuals |

## Power BI relationships (all one-to-many, single direction)
- dim_date[date] -> fact_orders[order_date], fact_feedback[feedback_date], fact_inventory[date], fact_marketing[date]
- dim_customers[customer_id] -> fact_orders[customer_id], fact_feedback[customer_id]
- dim_products[product_id] -> fact_orders[product_id], fact_inventory[product_id]
- fact_orders[order_id] -> fact_feedback[order_id] (one-to-one; both directions optional)
- dim_rating[rating] -> fact_feedback[rating]

## Cleaning decisions and assumptions
1. **Revenue = `line_revenue` (quantity x unit_price).** `billed_total` (the original order_total) is kept but only 0.02% of orders match quantity x unit_price, so it is not used for KPIs. Totals: line_revenue Rs 49.7L vs billed_total Rs 110.1L.
2. **New vs Repeat** is derived from each customer's order sequence (`customer_type`). The source `registration_date` is after the first order for ~51% of orders, so it is not used. It is kept with a `registered_after_first_order` flag.
3. **Dropped from customers:** email, phone, address (PII, unneeded); `total_orders` and `avg_order_value` (sum to 26,229 orders vs 5,000 real). Recomputed as `orders_count` and `lifetime_revenue`. 328 customers have no orders (`has_ordered = 0`).
4. **Dropped from orders:** `store_id` and `delivery_partner_id`. Each value is unique per order (5,000 distinct), so they carry no analytical value.
5. **`delay_minutes`** = actual minus promised delivery time (verified); negative means early. `delay_reason` is "Traffic" for every delayed order and is blanked for on-time orders (the raw data logs it on 1,568 on-time orders too).
6. **Inventory:** daily file only. `blinkit_inventoryNew.csv` is dropped (12.5K duplicate product-month rows, totals do not match the daily file). In 39% of daily rows damaged_stock exceeds stock_received (flagged in `damaged_exceeds_received`), so treat damage rates with caution.
7. **Marketing:** the source `roas` column does not match revenue/spend (kept as `roas_reported`). Use `roas_calculated`. Overall calculated ROAS is 1.97.
8. **Partial months:** Mar 2023 (starts 16th) and Nov 2024 (ends 4th) are flagged `is_partial_month` in dim_date. Exclude them from monthly trend comparisons.
9. **No peak hour:** orders are spread evenly across all 24 hours.
