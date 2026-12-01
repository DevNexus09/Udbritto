"""Demo data for presenting the app: one account per role, live listings/needs, two months of
order history (ratings, fees, invoices), chats and notifications. Dev/staging only.

    uv run python -m app.demo_seed

All accounts share DEMO_PASSWORD; logins are listed in docs/DEMO.md. Runs once: it stops if
`demo_admin` exists. To re-seed, recreate the DB (alembic downgrade base && upgrade head).
Times are relative to now, so seed shortly before a demo (active listings expire in hours).
"""

import asyncio
import random
import sys
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal, engine
from app.models import (
    FeeEntry,
    Invoice,
    Listing,
    Need,
    Notification,
    Order,
    OrderEvent,
    OrderMessage,
    Org,
    Rating,
    User,
)
from app.services import trust
from app.services.auth import hash_password
from app.services.fees import fee_math, month_of
from app.services.safety_rules import DHAKA

DEMO_PASSWORD = "Udbritto-Demo-2026"  # noqa: S105 - demo-only, documented in docs/DEMO.md
NOW = datetime.now(UTC)
rnd = random.Random(42)  # noqa: S311 - reproducible demo data, not crypto


def ago(hours: float = 0, days: float = 0) -> datetime:
    return NOW - timedelta(hours=hours, days=days)


def later(hours: float = 0, days: float = 0) -> datetime:
    return NOW + timedelta(hours=hours, days=days)


# key: (type, name_bn, name_en, lat, lng, address, zone, phone, status, (first, last))
ORGS: dict[str, tuple[Any, ...]] = {
    "restaurant": (
        "restaurant",
        "রহমান কাচ্চি ঘর",
        "Rahman Kacchi Ghor",
        23.7465,
        90.3760,
        "বাড়ি ১২, রোড ৭, ধানমন্ডি, ঢাকা ১২০৫",
        "Dhanmondi",
        "+8801700000101",
        "approved",
        ("রাশেদ", "রহমান"),
    ),
    "bakery": (
        "restaurant",
        "স্বাদ বেকারি অ্যান্ড ক্যাফে",
        "Shad Bakery & Cafe",
        23.7590,
        90.3620,
        "১৪/বি তাজমহল রোড, মোহাম্মদপুর, ঢাকা ১২০৭",
        "Mohammadpur",
        "+8801700000102",
        "approved",
        ("নুসরাত", "জাহান"),
    ),
    "supershop": (
        "restaurant",
        "সবুজ পাতা সুপারশপ",
        "Sobuj Pata Supershop",
        23.7925,
        90.4078,
        "প্লট ৩২, গুলশান অ্যাভিনিউ, গুলশান ১, ঢাকা ১২১২",
        "Gulshan",
        "+8801700000103",
        "approved",
        ("তানভীর", "হাসান"),
    ),
    "ngo": (
        "ngo",
        "আশার আলো ফাউন্ডেশন",
        "Ashar Alo Foundation",
        23.8060,
        90.3680,
        "সেকশন ১০, ব্লক সি, মিরপুর, ঢাকা ১২১৬",
        "Mirpur",
        "+8801700000201",
        "approved",
        ("ফারহানা", "আক্তার"),
    ),
    "orphanage": (
        "orphanage",
        "শিশু নিলয় এতিমখানা",
        "Shishu Niloy Orphanage",
        23.7190,
        90.3880,
        "২৭ লালবাগ রোড, লালবাগ, ঢাকা ১২১১",
        "Lalbagh",
        "+8801700000301",
        "approved",
        ("আব্দুল", "করিম"),
    ),
    "kitchen": (
        "community_kitchen",
        "মোহাম্মদপুর কমিউনিটি কিচেন",
        "Mohammadpur Community Kitchen",
        23.7650,
        90.3580,
        "জেনেভা ক্যাম্প সংলগ্ন, মোহাম্মদপুর, ঢাকা ১২০৭",
        "Mohammadpur",
        "+8801700000401",
        "approved",
        ("সুমাইয়া", "ইসলাম"),
    ),
    "pending": (
        "ngo",
        "নতুন দিগন্ত সমাজকল্যাণ সংস্থা",
        "Notun Digonto Welfare Society",
        23.8103,
        90.4125,
        "বাড্ডা লিংক রোড, ঢাকা ১২১২",
        "Badda",
        "+8801700000501",
        "pending",
        ("মাহমুদ", "হোসেন"),
    ),
}
DONORS = ("restaurant", "bakery", "supershop")
RECIPIENTS = ("ngo", "orphanage", "kitchen")

# What each donor sells/gives: (kind, title, unit, price, storage, allergens, description)
MENU: dict[str, list[tuple[Any, ...]]] = {
    "restaurant": [
        (
            "cooked_meal",
            "কাচ্চি বিরিয়ানি",
            "portion",
            60,
            "hot_held",
            [],
            "আজ দুপুরের অতিরিক্ত কাচ্চি, খাসির মাংস ও আলু সহ। ফয়েল প্যাকে দেওয়া হবে।",
        ),
        (
            "cooked_meal",
            "ডাল-ভাত-সবজি",
            "portion",
            0,
            "hot_held",
            [],
            "সাদা ভাত, মসুর ডাল ও মিক্সড সবজি। দান হিসেবে দেওয়া হচ্ছে।",
        ),
        (
            "cooked_meal",
            "চিকেন রোস্ট ও পোলাও",
            "portion",
            50,
            "chilled",
            ["dairy"],
            "গতকালের বিয়ের অনুষ্ঠানের বাড়তি খাবার, ফ্রিজে রাখা। গরম করে খেতে হবে।",
        ),
        (
            "cooked_meal",
            "বিফ তেহারি",
            "portion",
            55,
            "hot_held",
            ["beef"],
            "দুপুরের তেহারি, পরিষ্কার পাত্রে।",
        ),
    ],
    "bakery": [
        (
            "ingredient",
            "পাউরুটি (বড় প্যাকেট)",
            "pack",
            20,
            "sealed",
            ["gluten"],
            "আজ সকালে বানানো, মেয়াদ কাল পর্যন্ত। সিল করা প্যাকেট।",
        ),
        (
            "cooked_meal",
            "ভেজিটেবল রোল ও সিঙ্গারা",
            "pcs",
            0,
            "ambient_cooked",
            ["gluten"],
            "বিকেলের নাস্তার বাড়তি অংশ, দান।",
        ),
        (
            "ingredient",
            "বাটার বান",
            "pack",
            15,
            "sealed",
            ["gluten", "dairy", "egg"],
            "৬টির প্যাকেট, মেয়াদ কাল পর্যন্ত।",
        ),
    ],
    "supershop": [
        (
            "ingredient",
            "আলু (দেশি)",
            "kg",
            15,
            "whole_produce",
            [],
            "সামান্য দাগ আছে, তবে খাওয়ার উপযোগী। বস্তায় দেওয়া যাবে।",
        ),
        (
            "ingredient",
            "পাকা কলা (সাগর)",
            "kg",
            0,
            "whole_produce",
            [],
            "বেশি পেকে যাওয়ায় বিক্রি হচ্ছে না, দান করা হচ্ছে।",
        ),
        (
            "ingredient",
            "মুরগির ডিম",
            "pcs",
            8,
            "whole_produce",
            ["egg"],
            "ট্রে-তে ৩০টি করে। কয়েকটির খোসায় দাগ, ভেতরে ভালো।",
        ),
        (
            "ingredient",
            "মিনিকেট চাল",
            "kg",
            45,
            "sealed",
            [],
            "৫ কেজির বস্তা, প্যাকেট ছেঁড়া তাই বিক্রি করা যাচ্ছে না।",
        ),
    ],
}


def mk_user(
    username: str, first: str, last: str, org: Org | None, role: str | None, admin: bool = False
) -> User:
    return User(
        id=uuid.uuid4(),
        first_name=first,
        last_name=last,
        username=username,
        email=f"{username}@demo.udbritto.test",
        email_verified_at=ago(days=70),
        password_hash=hash_password(DEMO_PASSWORD),
        org_id=org.id if org else None,
        role=role,
        is_admin=admin,
        created_at=ago(days=70),
    )


# Order lifecycle: the happy path, then which side moves each step.
PATH = ["requested", "accepted", "transport_agreed", "ready_for_pickup", "picked_up", "completed"]
ACTOR = {
    "requested": "recipient",
    "accepted": "donor",
    "transport_agreed": "recipient",
    "ready_for_pickup": "donor",
    "picked_up": "donor",
    "completed": "recipient",
    "declined": "donor",
    "cancelled": "recipient",
    "disputed": "recipient",
    "resolved": "admin",
    "expired": "system",
    "no_show": "system",
}
DETOUR = {  # final status -> path that reaches it
    "declined": ["requested", "declined"],
    "cancelled": ["requested", "accepted", "cancelled"],
    "expired": ["requested", "expired"],
    "no_show": ["requested", "accepted", "transport_agreed", "no_show"],
    "disputed": PATH[:5] + ["disputed"],
    "resolved": PATH[:5] + ["disputed", "resolved"],
}


class Seeder:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.orgs: dict[str, Org] = {}
        self.users: dict[str, User] = {}
        self.orders: list[tuple[Order, Listing]] = []
        self.fee_pct = get_settings().fee_pct or Decimal(5)  # demo shows fees even if unset

    def listing(
        self,
        donor: str,
        item: int,
        qty: Decimal | int,
        posted: datetime,
        deadline: datetime,
        remaining: Decimal | int | None = None,
        status: str = "active",
    ) -> Listing:
        kind, title, unit, price, storage, allergens, desc = MENU[donor][item]
        cooked = posted - timedelta(minutes=40) if kind == "cooked_meal" else None
        if storage == "chilled" and cooked:
            cooked = posted - timedelta(hours=3)
        lst = Listing(
            id=uuid.uuid4(),
            org_id=self.orgs[donor].id,
            kind=kind,
            title_bn=title,
            description=desc,
            quantity=Decimal(qty),
            qty_remaining=Decimal(qty if remaining is None else remaining),
            unit=unit,
            price_per_unit=price,
            storage=storage,
            cooked_at=cooked,
            expiry_date=(deadline.astimezone(DHAKA).date() if storage == "sealed" else None),
            allergens=allergens,
            photos=[],
            pickup_from=posted,
            deadline=deadline,
            status=status,
            created_at=posted,
        )
        self.db.add(lst)
        return lst

    def order(
        self,
        lst: Listing,
        recipient: str,
        qty: Decimal | int,
        final: str,
        at: datetime,
        mode: str = "self",
        cost: int = 0,
        need: Need | None = None,
    ) -> Order:
        steps = PATH[: PATH.index(final) + 1] if final in PATH else DETOUR[final]
        donor_org = next(o for o in self.orgs.values() if o.id == lst.org_id)
        rec_org = self.orgs[recipient]
        qty = Decimal(qty)
        o = Order(
            id=uuid.uuid4(),
            listing_id=lst.id,
            recipient_org_id=rec_org.id,
            need_id=need.id if need else None,
            created_by=self.users[recipient].id,
            status=final,
            qty_requested=qty,
            unit_price=lst.price_per_unit,
            title_snapshot=lst.title_bn,
            unit_snapshot=lst.unit,
            created_at=at,
        )
        self.db.add(o)
        t = at
        for i, step in enumerate(steps):
            t = at + timedelta(minutes=20 * i)
            if step == "accepted":
                o.qty_accepted, o.accepted_at = qty, t
                o.handover_code = f"{rnd.randrange(10_000):04d}"  # noqa: S311
            elif step == "transport_agreed":
                o.transport_mode, o.transport_cost = mode, cost
                if mode == "rider":
                    o.rider_name, o.rider_phone = "মোঃ সেলিম (রিকশা)", "+8801800000901"
                o.transport_version, o.transport_proposed_by = 1, rec_org.id
                o.transport_proposed_at, o.transport_agreed_at = t - timedelta(minutes=10), t
            elif step == "picked_up":
                o.picked_up_at = t
            elif step == "completed":
                o.qty_received, o.condition, o.received_at = qty, "ok", t
            elif step == "disputed":
                o.qty_received, o.condition, o.received_at = qty - 1, "concerns", t
            elif step == "resolved":
                o.resolution_note = "রেস্টুরেন্ট ও প্রতিষ্ঠানের সাথে কথা হয়েছে; খাবার ঠিক ছিল, প্যাকেট ভেঙেছিল।"
            elif step == "cancelled":
                o.cancel_reason, o.cancelled_by = "গাড়ি পাওয়া যায়নি", rec_org.id
            elif step == "no_show":
                o.no_show_by = "recipient"
            side = ACTOR[step]
            actor = (
                self.users[recipient]
                if side == "recipient"
                else self.users[self.donor_key(donor_org)]
                if side == "donor"
                else self.users["admin"]
                if side == "admin"
                else None
            )
            self.db.add(
                OrderEvent(
                    order_id=o.id,
                    at=t,
                    actor_user_id=actor.id if actor else None,
                    actor_kind=side,
                    from_status=steps[i - 1] if i else None,
                    to_status=step,
                )
            )
        self.orders.append((o, lst))
        return o

    def donor_key(self, org: Org) -> str:
        return next(k for k, v in self.orgs.items() if v.id == org.id)

    async def run(self) -> None:
        db = self.db
        for key, (typ, bn, en, lat, lng, addr, zone, phone, status, _) in ORGS.items():
            self.orgs[key] = Org(
                id=uuid.uuid4(),
                type=typ,
                name_bn=bn,
                name_en=en,
                lat=lat,
                lng=lng,
                address=addr,
                zone=zone,
                contact_phone=phone,
                verification_status=status,
                reviewed_at=ago(days=68) if status == "approved" else None,
                created_at=ago(days=69) if status == "approved" else ago(hours=5),
            )
        db.add_all(self.orgs.values())
        await db.flush()
        for key, org in self.orgs.items():
            first, last = ORGS[key][-1]
            self.users[key] = mk_user(f"demo_{key}", first, last, org, "manager")
        self.users["staff"] = mk_user(
            "demo_restaurant_staff", "জসিম", "উদ্দিন", self.orgs["restaurant"], "staff"
        )
        self.users["admin"] = mk_user("demo_admin", "সাদিয়া", "চৌধুরী", None, None, admin=True)
        db.add_all(self.users.values())
        await db.flush()

        self.history()
        live_orders = self.live()
        await db.flush()
        self.ratings_and_fees()
        self.chat_and_bell(live_orders)
        await db.flush()
        for org in self.orgs.values():
            await trust.recompute(db, org.id, NOW)
        await db.commit()

    def history(self) -> None:
        """~60 days of finished orders, mostly completed, a few of every other ending."""
        endings = ["completed"] * 22 + ["declined", "cancelled", "expired", "resolved"]
        rnd.shuffle(endings)
        for n, final in enumerate(endings):
            day = 58 - n * 2.2
            donor = DONORS[n % 3]
            item = rnd.randrange(len(MENU[donor]))
            unit = MENU[donor][item][2]
            qty = {
                "portion": rnd.choice([20, 25, 30, 40, 50]),
                "pcs": rnd.choice([30, 60, 90]),
                "pack": rnd.choice([10, 15, 20]),
                "kg": rnd.choice([10, 15, 20, 25]),
            }[unit]
            posted = ago(days=day, hours=rnd.randrange(2, 8))
            lst = self.listing(
                donor,
                item,
                qty,
                posted,
                posted + timedelta(hours=3),
                0,
                "fully_claimed" if final in ("completed", "resolved") else "withdrawn",
            )
            mode, cost = rnd.choice([("self", 0), ("rider", 120), ("restaurant_delivery", 150)])
            self.order(
                lst,
                RECIPIENTS[(n + n // 3) % 3],
                qty,
                final,
                posted + timedelta(minutes=15),
                mode,
                cost,
            )
        # one older recipient no-show (outside the 30-day window, so no block)
        lst = self.listing(
            "restaurant", 1, 30, ago(days=45), ago(days=45) + timedelta(hours=3), 0, "withdrawn"
        )
        self.order(lst, "kitchen", 30, "no_show", ago(days=45) + timedelta(minutes=10))

    def live(self) -> list[Order]:
        """What's on the map now, open needs, and orders at every in-flight step."""
        cooked_deadline = later(hours=2.5)  # hot_held: 4 h from cooking (40 min ago)
        biryani = self.listing("restaurant", 0, 60, ago(hours=0.5), cooked_deadline, 60)
        dal = self.listing("restaurant", 1, 40, ago(hours=0.5), cooked_deadline, 40)
        roast = self.listing("restaurant", 2, 25, ago(hours=1), later(hours=18), 25)
        bread = self.listing("bakery", 0, 40, ago(hours=2), later(hours=20), 40)
        rolls = self.listing("bakery", 1, 80, ago(hours=0.3), later(hours=0.9), 80)
        potato = self.listing("supershop", 0, 50, ago(hours=3), later(days=2), 50)
        banana = self.listing("supershop", 1, 20, ago(hours=1), later(days=1), 20)
        eggs = self.listing("supershop", 2, 240, ago(hours=4), later(days=2), 240)
        rice = self.listing("supershop", 3, 30, ago(hours=6), later(days=20), 30)
        self.listing("restaurant", 3, 30, ago(days=1), ago(hours=20), 30)  # shows as expired

        tonight = NOW.astimezone(DHAKA).replace(hour=19, minute=0, second=0, microsecond=0)
        if tonight < NOW:
            tonight += timedelta(days=1)
        needs = [
            Need(
                org_id=self.orgs["orphanage"].id,
                category="cooked_meal",
                what="রাতের খাবার — ৮০ জন শিশুর জন্য ভাত/বিরিয়ানি জাতীয় খাবার",
                quantity=80,
                unit="portion",
                max_budget_total=2400,
                window_start=NOW,
                window_end=tonight + timedelta(hours=2),
                transport_modes=["rickshaw", "cng"],
            ),
            Need(
                org_id=self.orgs["ngo"].id,
                category="ingredient",
                what="চাল, ডাল বা আলু — সাপ্তাহিক ত্রাণ প্যাকেটের জন্য",
                quantity=60,
                unit="kg",
                max_budget_total=0,
                window_start=NOW,
                window_end=later(days=4),
                transport_modes=["van", "cng"],
            ),
            Need(
                org_id=self.orgs["kitchen"].id,
                category="ingredient",
                what="সবজি ও ডিম — আগামীকালের দুপুরের রান্নার জন্য",
                quantity=25,
                unit="kg",
                max_budget_total=600,
                window_start=NOW,
                window_end=later(days=1),
                transport_modes=["rickshaw", "van"],
            ),
            Need(
                org_id=self.orgs["orphanage"].id,
                category="ingredient",
                what="সকালের নাস্তার পাউরুটি",
                quantity=20,
                unit="pack",
                max_budget_total=300,
                window_start=ago(days=6),
                window_end=ago(days=5),
                status="fulfilled",
                created_at=ago(days=6),
            ),
        ]
        self.db.add_all(needs)
        for nd in needs:
            nd.id = uuid.uuid4()

        live = [
            self.order(biryani, "orphanage", 40, "requested", ago(hours=0.2), need=needs[0]),
            self.order(dal, "kitchen", 20, "accepted", ago(hours=0.4)),
            self.order(bread, "orphanage", 15, "transport_agreed", ago(hours=1.5), "rider", 80),
            self.order(potato, "ngo", 25, "ready_for_pickup", ago(hours=2.5), "self"),
            self.order(roast, "ngo", 10, "picked_up", ago(hours=0.9), "restaurant_delivery", 150),
            self.order(rolls, "kitchen", 30, "requested", ago(hours=0.1)),
        ]
        for o, lst in [(o, lst) for o, lst in self.orders if o in live]:
            if o.qty_accepted:
                lst.qty_remaining -= o.qty_accepted
        # last month's fulfilled bread need, linked to a completed order
        old = self.listing("bakery", 0, 20, ago(days=6), ago(days=5), 0, "fully_claimed")
        self.order(
            old,
            "orphanage",
            20,
            "completed",
            ago(days=6) + timedelta(hours=1),
            "rider",
            70,
            needs[3],
        )
        _ = (banana, eggs, rice)  # open, unclaimed: shown on the map and in "near your need"
        return live

    def ratings_and_fees(self) -> None:
        donor_tags = [["as_described", "good_packaging"], ["on_time"], ["as_described"], []]
        rec_tags = [["on_time", "polite"], ["polite"], ["on_time"], []]
        comments = [
            "খাবার খুব ভালো ছিল, বাচ্চারা খুশি হয়েছে।",
            "সময়মতো দিয়েছেন, ধন্যবাদ।",
            "প্যাকেজিং আরও ভালো হতে পারত।",
            None,
        ]
        fees: dict[tuple[uuid.UUID, str], list[FeeEntry]] = defaultdict(list)
        for o, lst in self.orders:
            if o.status not in ("completed", "resolved"):
                continue
            stars = rnd.choice([5, 5, 5, 4, 4, 3]) if o.status == "completed" else 3
            i = rnd.randrange(4)
            self.db.add_all(
                [
                    Rating(
                        order_id=o.id,
                        rater_org_id=o.recipient_org_id,
                        ratee_org_id=lst.org_id,
                        stars=stars,
                        tags=donor_tags[i] if stars > 3 else ["quality_issue"],
                        comment=comments[i] if stars > 3 else comments[2],
                        created_at=o.received_at,
                    ),
                    Rating(
                        order_id=o.id,
                        rater_org_id=lst.org_id,
                        ratee_org_id=o.recipient_org_id,
                        stars=rnd.choice([5, 5, 4]),
                        tags=rec_tags[i],
                        created_at=o.received_at,
                    ),
                ]
            )
            if o.unit_price and o.received_at and o.qty_received:
                value, fee = fee_math(o.qty_received, o.unit_price, self.fee_pct)
                fe = FeeEntry(
                    order_id=o.id,
                    org_id=lst.org_id,
                    food_value=value,
                    fee_pct=self.fee_pct,
                    fee_amount=fee,
                    invoice_month=month_of(o.received_at),
                    created_at=o.received_at,
                )
                self.db.add(fe)
                fees[(lst.org_id, fe.invoice_month)].append(fe)
        this_month, last_month = month_of(NOW), month_of(NOW.replace(day=1) - timedelta(days=1))
        for (org_id, month), rows in fees.items():
            if month == this_month:
                continue  # still open, invoiced by the monthly job
            paid = month < last_month
            first = date.fromisoformat(month + "-01")
            issued = datetime(first.year, first.month, 28, tzinfo=UTC) + timedelta(days=4)
            self.db.add(
                Invoice(
                    org_id=org_id,
                    month=month,
                    total_food_value=sum(r.food_value for r in rows),
                    total_fee=sum(r.fee_amount for r in rows),
                    status="paid" if paid else "issued",
                    issued_at=issued,
                    paid_at=issued + timedelta(days=3) if paid else None,
                    paid_ref=f"bKash TRX DEMO{rnd.randrange(10**6):06d}" if paid else None,
                    paid_by=self.users["admin"].id if paid else None,
                )
            )
            if paid:
                for r in rows:
                    r.paid_at = issued + timedelta(days=3)

    def chat_and_bell(self, live: list[Order]) -> None:
        o = live[2]  # bread → orphanage, rider agreed
        bakery, orphanage = self.orgs["bakery"], self.orgs["orphanage"]
        for i, (org, who, body) in enumerate(
            [
                (
                    orphanage,
                    "orphanage",
                    "আসসালামু আলাইকুম, আমাদের রিকশাচালক সেলিম ভাই আসবেন। ৪টার দিকে পৌঁছাবেন।",
                ),
                (bakery, "bakery", "ঠিক আছে, পেছনের গেটে কাউন্টারে বললেই হবে। প্যাকেট রেডি থাকবে।"),
                (orphanage, "orphanage", "ধন্যবাদ! বাচ্চাদের সকালের নাস্তা হয়ে যাবে।"),
            ]
        ):
            self.db.add(
                OrderMessage(
                    order_id=o.id,
                    org_id=org.id,
                    user_id=self.users[who].id,
                    body=body,
                    created_at=o.created_at + timedelta(minutes=30 + 5 * i),
                )
            )

        def bell(user: str, typ: str, payload: dict[str, Any], at: datetime, read: bool) -> None:
            self.db.add(
                Notification(
                    user_id=self.users[user].id,
                    type=typ,
                    payload=payload,
                    created_at=at,
                    read_at=at if read else None,
                )
            )

        for o in live:
            lst = next(lst for oo, lst in self.orders if oo is o)
            donor = self.donor_key(next(v for v in self.orgs.values() if v.id == lst.org_id))
            rec = next(k for k, v in self.orgs.items() if v.id == o.recipient_org_id)
            base = {"title": o.title_snapshot, "order_id": str(o.id)}
            bell(
                donor,
                "order_requested",
                {**base, "org": self.orgs[rec].name_bn},
                o.created_at,
                o.status != "requested",
            )
            if o.accepted_at:
                bell(
                    rec,
                    "order_accepted",
                    {**base, "org": self.orgs[donor].name_bn},
                    o.accepted_at,
                    False,
                )
            if o.status == "ready_for_pickup":
                bell(
                    rec,
                    "order_ready",
                    {**base, "org": ""},
                    o.created_at + timedelta(hours=1),
                    False,
                )
        bell(
            "restaurant",
            "need_match",
            {
                "org": self.orgs["orphanage"].name_bn,
                "title": "রাতের খাবার — ৮০ জন শিশু",
                "kind": "cooked_meal",
            },
            ago(hours=0.3),
            False,
        )
        for key in DONORS + RECIPIENTS:
            bell(key, "verification", {"status": "approved"}, ago(days=68), True)


async def main() -> int:
    if get_settings().env == "prod":
        print("Refusing to seed demo data in prod.", file=sys.stderr)
        return 1
    try:
        async with SessionLocal() as db:
            if await db.scalar(select(User.id).where(User.username == "demo_admin")):
                print("Demo data already present (demo_admin exists). Nothing done.")
                return 0
            await Seeder(db).run()
    finally:
        await engine.dispose()
    print(f"Demo data seeded. Password for every demo_* account: {DEMO_PASSWORD}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
