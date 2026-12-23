"""Compact derived learning profiles, never a source of accounting evidence.

One row per complete local day. Longer periods are aggregations of those rows,
not duplicate persisted samples. IDs are stable and language independent.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from functools import lru_cache

DAY, WEEK, MONTH, SPRING, SUMMER, AUTUMN, WINTER, YEAR = range(1,9)
VERSION = 1
SEASON_IDS = {"spring":SPRING,"summer":SUMMER,"autumn":AUTUMN,"winter":WINTER}


@lru_cache(maxsize=4096)
def season_id(day, tz, hemisphere):
    from .seasons import astronomical_season
    return SEASON_IDS[astronomical_season(datetime.combine(day,time(12),tzinfo=tz), 1 if hemisphere=="north" else -1)]


def complete_days(candidates, seconds_by_day, tz, today):
    """Persist only fully evidenced, completed local days, including DST days."""
    rows=[]
    for day, energy in sorted(candidates.items()):
        if day>=today:
            continue
        a=datetime.combine(day,time.min,tzinfo=tz).astimezone(timezone.utc)
        b=datetime.combine(day+timedelta(days=1),time.min,tzinfo=tz).astimezone(timezone.utc)
        if abs(seconds_by_day[day]-(b-a).total_seconds())<1e-6:
            rows.append([day.isoformat(),format(energy,"f")])
    return {"version":VERSION,"rows":rows}


def aggregates(profile,tz=timezone.utc,hemisphere="north"):
    """Build daily, ISO-week, month, astronomical-season and year means.

    Each item includes total energy and observed day count; incomplete
    periods are never silently scaled to a full period.
    """
    if not isinstance(profile,dict) or profile.get("version")!=VERSION:
        return {}
    totals=defaultdict(lambda:[Decimal(0),0])
    seen=set()
    for raw_day,raw_energy in profile.get("rows",[]):
        day=date.fromisoformat(raw_day)
        value=Decimal(raw_energy)
        if day in seen or not value.is_finite() or value<0:
            raise ValueError("Invalid daily forecast profile")
        seen.add(day)
        sid=season_id(day,tz,hemisphere)
        season_year=day.year-1 if sid==(WINTER if hemisphere=="north" else SUMMER) and day.month<=3 else day.year
        iso=day.isocalendar()
        for key in ((DAY,day.isoformat()),(WEEK,f"{iso.year}-W{iso.week:02d}"),(MONTH,day.strftime("%Y-%m")),
                    (sid,str(season_year)),(YEAR,str(day.year))):
            totals[key][0]+=value;totals[key][1]+=1
    return {key:{"energy":total,"days":count,"mean":total/count} for key,(total,count) in totals.items()}


def model_rates(profile,tz,hemisphere):
    """Compute month and astronomical-season rates with recency weighting.

    Require a meaningful number of complete days per calendar month and
    season. The normal sparse-history model remains the fallback.
    """
    rows=aggregates(profile,tz,hemisphere)
    if not rows:return {},{}
    latest=max(int(key[:4]) for kind,key in rows if kind==YEAR)
    by_month=defaultdict(list);by_season=defaultdict(list)
    for (kind,key),entry in rows.items():
        if kind==MONTH and entry["days"]>=14:
            by_month[int(key[5:7])].append((entry,latest-int(key[:4])))
        elif kind in SEASON_IDS.values() and entry["days"]>=30:
            by_season[kind].append((entry,latest-int(key)))
    def weighted(items):
        weights=[Decimal(1)/(1+max(0,age)) * entry["days"] for entry,age in items]
        return sum((entry["mean"]*w for (entry,_),w in zip(items,weights)),Decimal(0))/sum(weights)
    return ({key:weighted(items) for key,items in by_month.items()},
            {key:weighted(items) for key,items in by_season.items()})
