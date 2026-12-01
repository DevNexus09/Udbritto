# Demo data

Seed a dev/staging DB with realistic, fictional Dhaka data for presenting the app:

```bash
cd apps/api && uv run python -m app.demo_seed
```

- Runs once (stops if `demo_admin` exists) and refuses when `ENV=prod`.
- Times are relative to the moment you seed. Cooked-food listings expire within 1–3 hours,
  so seed shortly before the demo. To re-seed, recreate the DB:
  `uv run alembic downgrade base && uv run alembic upgrade head`, then seed again.
- If `FEE_PCT` is unset, the demo fee history uses 5%.

## Logins

Password for every account: `Udbritto-Demo-2026` (`DEMO_PASSWORD` in `apps/api/app/demo_seed.py`).
Emails are `<username>@demo.udbritto.test` and already verified.

| Username | Role | Organisation | Area |
|---|---|---|---|
| `demo_restaurant` | Manager, restaurant | রহমান কাচ্চি ঘর | Dhanmondi |
| `demo_restaurant_staff` | Staff, same restaurant | রহমান কাচ্চি ঘর | Dhanmondi |
| `demo_bakery` | Manager, restaurant (bakery) | স্বাদ বেকারি অ্যান্ড ক্যাফে | Mohammadpur |
| `demo_supershop` | Manager, restaurant (grocery) | সবুজ পাতা সুপারশপ | Gulshan |
| `demo_ngo` | Manager, NGO | আশার আলো ফাউন্ডেশন | Mirpur |
| `demo_orphanage` | Manager, orphanage | শিশু নিলয় এতিমখানা | Lalbagh |
| `demo_kitchen` | Manager, community kitchen | মোহাম্মদপুর কমিউনিটি কিচেন | Mohammadpur |
| `demo_pending` | Manager, NGO awaiting approval | নতুন দিগন্ত সমাজকল্যাণ সংস্থা | Badda |
| `demo_admin` | Platform admin | — | — |

All organisations, people and phone numbers (`+88017000001xx`) are made up.

## What's in it

- **Live map**: 9 active listings (biryani, dal-bhat, chilled roast, bread, rolls, potatoes,
  bananas, eggs, rice), sold and donated, plus one expired listing.
- **Open needs**: orphanage dinner for 80 children, NGO 60 kg relief staples, kitchen
  vegetables/eggs; one fulfilled need in the history.
- **Orders at every live step**: requested (orphanage → biryani, kitchen → rolls), accepted
  (kitchen → dal), transport agreed with a rider and an order chat (orphanage ↔ bakery),
  ready for pickup (NGO → potatoes), picked up (NGO → roast).
- **History (~60 days)**: 23 completed orders, plus declined, cancelled, expired, a resolved
  dispute and an old no-show; ratings both ways, so every org has a trust score.
- **Money**: fee ledger, October invoices paid (bKash ref), November invoices issued.
- **Bell**: unread notifications for each live order, a need-match alert for the restaurant.

## A 5-minute tour

1. `demo_restaurant`: Notifications → the orphanage's request; accept it. My listings; post a
   new one with the AI parser. Invoices.
2. `demo_orphanage`: Browse map; my needs; the bread order's chat and handover code; ask the
   assistant "আমার চলমান অর্ডারগুলোর অবস্থা কী?" or "কাছে কী রান্না করা খাবার আছে?".
3. `demo_admin`: approve `demo_pending`'s organisation, view the resolved dispute, metrics.
4. Impact page (public): meals, kg, taka saved, CO₂e from the history.
