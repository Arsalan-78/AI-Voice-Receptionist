import pytest
from datetime import date, time
from app.db.session import AsyncSessionLocal
from app.db.models import Booking, BookingStatus, TimeSlot
from app.services.booking_service import (
    check_availability,
    save_booking,
    parse_date,
    parse_time,
    _is_within_business_hours,
    _generate_alternative_times,
)
from sqlalchemy import select, func


@pytest.mark.asyncio
async def test_parse_helpers():
    assert parse_date("2026-08-28") == date(2026, 8, 28)
    assert parse_time("15:00") == time(15, 0)
    assert parse_time("3:00 PM") == time(15, 0)


@pytest.mark.asyncio
async def test_business_hours_helper_wednesday():
    ok, _ = _is_within_business_hours(date(2026, 8, 26), time(14, 0))
    assert ok is True


@pytest.mark.asyncio
async def test_business_hours_helper_sunday_closed():
    ok, msg = _is_within_business_hours(date(2026, 8, 30), time(14, 0))
    assert ok is False
    assert "Sunday" in msg


@pytest.mark.asyncio
async def test_business_hours_helper_before_opening():
    ok, msg = _is_within_business_hours(date(2026, 8, 26), time(9, 0))
    assert ok is False
    assert "before opening" in msg.lower() or "opens" in msg.lower()


@pytest.mark.asyncio
async def test_business_hours_helper_after_closing():
    ok, msg = _is_within_business_hours(date(2026, 8, 26), time(19, 30))
    assert ok is False
    assert "after closing" in msg.lower() or "closes" in msg.lower()


@pytest.mark.asyncio
async def test_business_hours_helper_exactly_closing():
    ok, _ = _is_within_business_hours(date(2026, 8, 26), time(19, 0))
    assert ok is False


@pytest.mark.asyncio
async def test_business_hours_helper_boundary():
    ok, _ = _is_within_business_hours(date(2026, 8, 26), time(10, 0))
    assert ok is True
    ok, _ = _is_within_business_hours(date(2026, 8, 26), time(18, 59))
    assert ok is True


def test_generate_alternative_times_wednesday():
    times = _generate_alternative_times(date(2026, 8, 26))
    assert len(times) > 0
    assert "10:00" in times
    assert "14:30" in times
    assert "18:30" in times
    assert "19:00" not in times


def test_generate_alternative_times_sunday():
    times = _generate_alternative_times(date(2026, 8, 30))
    assert times == []


# ── Requirement A: No TimeSlot + within hours + no booking => available ──────

@pytest.mark.asyncio
async def test_A_available_no_timeslot_within_hours_no_booking():
    async with AsyncSessionLocal() as db:
        test_date = "2026-08-27"
        test_time = "14:30"

        stmt = select(TimeSlot).where(
            TimeSlot.service == "facial",
            TimeSlot.date == date(2026, 8, 27),
            TimeSlot.time == time(14, 30),
        )
        res = await db.execute(stmt)
        assert res.scalars().first() is None

        res = await check_availability(db, "facial", test_date, test_time)
        assert res["available"] is True
        assert res["service"] == "facial"
        assert res["date"] == "2026-08-27"
        assert res["time"] == "14:30"


# ── Requirement B: Existing confirmed booking => unavailable ────────────────

@pytest.mark.asyncio
async def test_B_unavailable_existing_confirmed_booking():
    async with AsyncSessionLocal() as db:
        test_date = "2026-09-02"
        test_time = "11:00"
        d = date(2026, 9, 2)
        t = time(11, 0)

        cleanup = select(Booking).where(
            Booking.service.ilike("haircut"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        cres = await db.execute(cleanup)
        for b in cres.scalars().all():
            await db.delete(b)

        cleanup_slot = select(TimeSlot).where(
            TimeSlot.service.ilike("haircut"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        sres = await db.execute(cleanup_slot)
        for s in sres.scalars().all():
            await db.delete(s)
        await db.commit()

        import uuid as _uuid
        booking = Booking(
            id=_uuid.uuid4(),
            caller_number="+15550000000",
            customer_name="Existing Customer",
            service="haircut",
            requested_date=d,
            requested_time=t,
            status=BookingStatus.confirmed,
        )
        db.add(booking)
        await db.commit()

        res = await check_availability(db, "haircut", test_date, test_time)
        assert res["available"] is False
        assert "not available" in res["message"].lower()

        cleanup2 = select(Booking).where(
            Booking.service.ilike("haircut"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        cres2 = await db.execute(cleanup2)
        for b in cres2.scalars().all():
            await db.delete(b)
        cleanup_slot2 = select(TimeSlot).where(
            TimeSlot.service.ilike("haircut"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        sres2 = await db.execute(cleanup_slot2)
        for s in sres2.scalars().all():
            await db.delete(s)
        await db.commit()


# ── Requirement C: Explicit TimeSlot is_available=False => unavailable ──────

@pytest.mark.asyncio
async def test_C_unavailable_explicit_blocked_timeslot():
    async with AsyncSessionLocal() as db:
        test_date = "2026-09-03"
        test_time = "15:00"
        d = date(2026, 9, 3)
        t = time(15, 0)

        cleanup = select(TimeSlot).where(
            TimeSlot.service.ilike("manicure"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        sres = await db.execute(cleanup)
        for s in sres.scalars().all():
            await db.delete(s)
        cleanup_bookings = select(Booking).where(
            Booking.service.ilike("manicure"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        bres = await db.execute(cleanup_bookings)
        for b in bres.scalars().all():
            await db.delete(b)
        await db.commit()

        blocked = TimeSlot(service="manicure", date=d, time=t, is_available=False)
        db.add(blocked)
        await db.commit()

        res = await check_availability(db, "manicure", test_date, test_time)
        assert res["available"] is False

        cleanup2 = select(TimeSlot).where(
            TimeSlot.service.ilike("manicure"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        sres2 = await db.execute(cleanup2)
        for s in sres2.scalars().all():
            await db.delete(s)
        await db.commit()


# ── Requirement D: No TimeSlot + outside business hours => unavailable ──────

@pytest.mark.asyncio
async def test_D_unavailable_no_timeslot_outside_hours():
    async with AsyncSessionLocal() as db:
        test_date = "2026-08-27"
        test_time = "21:00"

        stmt = select(TimeSlot).where(
            TimeSlot.service == "massage",
            TimeSlot.date == date(2026, 8, 27),
            TimeSlot.time == time(21, 0),
        )
        res = await db.execute(stmt)
        assert res.scalars().first() is None

        res = await check_availability(db, "massage", test_date, test_time)
        assert res["available"] is False
        assert "closing" in res["message"].lower() or "closes" in res["message"].lower()


# ── Requirement E: Sunday => unavailable ─────────────────────────────────────

@pytest.mark.asyncio
async def test_E_unavailable_sunday():
    async with AsyncSessionLocal() as db:
        test_date = "2026-08-30"
        test_time = "14:00"

        res = await check_availability(db, "facial", test_date, test_time)
        assert res["available"] is False
        assert "Sunday" in res["message"]


# ── Requirement F: check_availability is READ-ONLY ───────────────────────────

@pytest.mark.asyncio
async def test_F_check_availability_read_only():
    async with AsyncSessionLocal() as db:
        test_date = "2026-09-04"
        test_time = "13:00"
        d = date(2026, 9, 4)
        t = time(13, 0)

        cleanup_ts = select(TimeSlot).where(
            TimeSlot.service.ilike("pedicure"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        tscount_before_q = await db.execute(
            select(func.count()).select_from(
                select(TimeSlot).where(TimeSlot.service.ilike("pedicure")).subquery()
            )
        )
        tscount_before = tscount_before_q.scalar_one()

        bcount_before_q = await db.execute(
            select(func.count()).select_from(
                select(Booking).where(Booking.service.ilike("pedicure")).subquery()
            )
        )
        bcount_before = bcount_before_q.scalar_one()

        res = await check_availability(db, "pedicure", test_date, test_time)
        assert res["available"] is True

        await db.commit()

        tscount_after_q = await db.execute(
            select(func.count()).select_from(
                select(TimeSlot).where(TimeSlot.service.ilike("pedicure")).subquery()
            )
        )
        tscount_after = tscount_after_q.scalar_one()

        bcount_after_q = await db.execute(
            select(func.count()).select_from(
                select(Booking).where(Booking.service.ilike("pedicure")).subquery()
            )
        )
        bcount_after = bcount_after_q.scalar_one()

        assert tscount_before == tscount_after
        assert bcount_before == bcount_after


# ── Requirement G: save_booking works and prevents double booking ────────────

@pytest.mark.asyncio
async def test_G_save_booking_and_double_booking_prevention():
    async with AsyncSessionLocal() as db:
        test_date = "2026-09-05"
        test_time = "12:00"
        d = date(2026, 9, 5)
        t = time(12, 0)

        cleanup_b = select(Booking).where(
            Booking.service.ilike("hair-color"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        for b in (await db.execute(cleanup_b)).scalars().all():
            await db.delete(b)
        cleanup_s = select(TimeSlot).where(
            TimeSlot.service.ilike("hair-color"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        for s in (await db.execute(cleanup_s)).scalars().all():
            await db.delete(s)
        await db.commit()

        res1 = await save_booking(
            db=db,
            service="hair-color",
            date_str=test_date,
            time_str=test_time,
            customer_name="First Customer",
            customer_phone="+15551112222",
        )
        assert res1["success"] is True
        assert "booking_id" in res1
        assert res1["customer_name"] == "First Customer"

        booking_stmt = select(Booking).where(
            Booking.service.ilike("hair-color"),
            Booking.requested_date == d,
            Booking.requested_time == t,
            Booking.status == BookingStatus.confirmed,
        )
        booking_res = await db.execute(booking_stmt)
        created_booking = booking_res.scalars().first()
        assert created_booking is not None
        assert created_booking.customer_name == "First Customer"

        slot_stmt = select(TimeSlot).where(
            TimeSlot.service.ilike("hair-color"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        slot_res = await db.execute(slot_stmt)
        created_slot = slot_res.scalars().first()
        assert created_slot is not None
        assert created_slot.is_available is False

        res2 = await save_booking(
            db=db,
            service="hair-color",
            date_str=test_date,
            time_str=test_time,
            customer_name="Second Customer",
            customer_phone="+15553334444",
        )
        assert res2["success"] is False
        assert "already booked" in res2["error"].lower() or "not available" in res2["error"].lower()

        res3 = await check_availability(db, "hair-color", test_date, test_time)
        assert res3["available"] is False

        cleanup_b2 = select(Booking).where(
            Booking.service.ilike("hair-color"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        for b in (await db.execute(cleanup_b2)).scalars().all():
            await db.delete(b)
        cleanup_s2 = select(TimeSlot).where(
            TimeSlot.service.ilike("hair-color"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        for s in (await db.execute(cleanup_s2)).scalars().all():
            await db.delete(s)
        await db.commit()


@pytest.mark.asyncio
async def test_booking_service_db_flow_legacy_preserved():
    async with AsyncSessionLocal() as db:
        test_date = "2026-09-01"
        test_time = "10:00"

        d = date(2026, 9, 1)
        t = time(10, 0)

        cleanup_b = select(Booking).where(
            Booking.service.ilike("haircut"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        for b in (await db.execute(cleanup_b)).scalars().all():
            await db.delete(b)
        cleanup_s = select(TimeSlot).where(
            TimeSlot.service.ilike("haircut"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        for s in (await db.execute(cleanup_s)).scalars().all():
            await db.delete(s)
        await db.commit()

        avail_res = await check_availability(db, "haircut", test_date, test_time)
        assert avail_res["available"] is True

        save_res = await save_booking(
            db=db,
            service="haircut",
            date_str=test_date,
            time_str=test_time,
            customer_name="Bob Test",
            customer_phone="+15559876543"
        )
        assert save_res["success"] is True
        assert "booking_id" in save_res

        avail_after = await check_availability(db, "haircut", test_date, test_time)
        assert avail_after["available"] is False

        cleanup_b2 = select(Booking).where(
            Booking.service.ilike("haircut"),
            Booking.requested_date == d,
            Booking.requested_time == t,
        )
        for b in (await db.execute(cleanup_b2)).scalars().all():
            await db.delete(b)
        cleanup_s2 = select(TimeSlot).where(
            TimeSlot.service.ilike("haircut"),
            TimeSlot.date == d,
            TimeSlot.time == t,
        )
        for s in (await db.execute(cleanup_s2)).scalars().all():
            await db.delete(s)
        await db.commit()


@pytest.mark.asyncio
async def test_save_booking_outside_business_hours_rejected():
    async with AsyncSessionLocal() as db:
        res = await save_booking(
            db=db,
            service="facial",
            date_str="2026-08-27",
            time_str="22:00",
            customer_name="Late Customer",
            customer_phone="+15559998888",
        )
        assert res["success"] is False


@pytest.mark.asyncio
async def test_save_booking_sunday_rejected():
    async with AsyncSessionLocal() as db:
        res = await save_booking(
            db=db,
            service="facial",
            date_str="2026-08-30",
            time_str="14:00",
            customer_name="Sunday Customer",
            customer_phone="+15557776666",
        )
        assert res["success"] is False
        assert "Sunday" in res["error"]
