"""Small comparable-period evidence for the daily forecast and advance run.

Original provider statements without a trustworthy per-direction meter match
are not silently attributed to a logical meter. Financial values are context,
never energy input, and prior payments are never booked into a new period.
"""
from datetime import date
from decimal import Decimal


def _number(value):
    n=Decimal(str(value))
    if not n.is_finite():
        raise ValueError("Invalid reference")
    return n


def references(settlements, predictions, *, meter_id, direction, contract_id, current_start, current_end):
    from .settlement_lifecycle import annual_final,lifecycle_state
    days=(current_end-current_start).days+1
    candidates=[]
    for row in settlements:
        if not annual_final(row) or lifecycle_state(row)!="active" or str(row.get("contract_id"))!=str(contract_id):
            continue
        try:
            a,b=date.fromisoformat(row["period_start"]),date.fromisoformat(row["period_end"])
            length=(b-a).days+1
            if b>=current_start or not 0.8<=length/days<=1.2:
                continue
            # A comparable season matters (January-to-December vs July-to-June).
            # Full annual spans can start in any month; short spans must match.
            if days<330 and a.month!=current_start.month:
                continue
            report=row["result_snapshot"]
            if report.get("incomplete_measurement_history") or report.get("unallocated_booking_ids"):
                continue
            lines=[l for l in report["lines"] if str(l["meter_id"])==str(meter_id) and l["direction"]==direction]
            if len(lines)!=1:
                continue
            line=lines[0]
            spans=line.get("assignment_windows",[])
            if spans and sum((date.fromisoformat(w["end"])-date.fromisoformat(w["start"])).days+1 for w in spans)!=length:
                continue
            intervals=line.get("intervals",[])
            if not intervals or intervals[0]["start"]!=a.isoformat() or intervals[-1]["end"]!=b.isoformat():
                continue
            energy=_number(line["energy_kwh"])
            energy_cost=_number(line["energy_amount"])
            base=_number(line["base_amount"])
            paid=_number(line["advances"])
            charges=_number(line.get("charges",0))
            balance=_number(line["balance"])
            if min(energy,energy_cost,paid,charges)<0:
                continue
            # Group formats vary by version. Count the contractual due dates
            # instead of treating a one-off payment as a recurring advance.
            due_months=(b.year-a.year)*12+b.month-a.month+1-(a.day>1)
            monthly=paid/Decimal(max(1,due_months))
            entry={"start":a.isoformat(),"end":b.isoformat(),"days":length,"energy_kwh":float(energy),
                   "energy_eur":float(energy_cost),"base_eur":float(base),"monthly_paid_eur":float(monthly),
                   "other_costs_eur":float(charges),"end_balance_eur":float(balance)}
            pred=predictions.get(a.isoformat()+"|"+b.isoformat())
            if pred and str(pred.get("contract_id"))==str(contract_id):
                projected=_number(pred.get("annual_energy_kwh"))
                if projected>0:
                    entry["forecast_energy_kwh"]=float(projected)
                    entry["forecast_error_kwh"]=float(energy-projected)
                    entry["forecast_error_percent"]=float((energy-projected)/projected*100)
            candidates.append(entry)
        except (KeyError,ValueError,TypeError,ArithmeticError,OverflowError):
            continue
    # Avoid double-counting partial/split or overlapping source reports.
    selected=[]
    for row in sorted(candidates,key=lambda v:v["end"],reverse=True):
        if any(row["start"]<=r["end"] and r["start"]<=row["end"] for r in selected):
            continue
        selected.append(row)
        if len(selected)==3:
            break
    return selected


def historical_prior(rows, *, period_days, observed, annual, elapsed_days, remaining_days):
    """Bound the influence of prior complete periods; current evidence wins."""
    if not rows or remaining_days<=0:
        return annual, {}
    weights=[Decimal(1)/(i+1) for i in range(len(rows))]
    total=sum(weights)
    def average(key):
        return sum((_number(r[key])*w for r,w in zip(rows,weights)),Decimal(0))/total
    historic=sum((_number(r["energy_kwh"])*Decimal(period_days)/Decimal(r["days"])*w
                  for r,w in zip(rows,weights)),Decimal(0))/total
    errors=[(_number(r["forecast_error_percent"])/100,w) for r,w in zip(rows,weights) if "forecast_error_percent" in r]
    bias=sum((e*w for e,w in errors),Decimal(0))/sum((w for _,w in errors),Decimal(0)) if errors else Decimal(0)
    bias=max(Decimal("-0.20"),min(Decimal("0.20"),bias))
    remaining=max(Decimal(0),annual-observed)
    weight=min(Decimal("0.35"),Decimal("0.35")*Decimal(str(remaining_days/(elapsed_days+remaining_days))))
    target=max(observed,historic)
    # The latest actual measurement always anchors the observed part.
    adjusted=observed+remaining*(1+bias*weight)
    forecast=max(observed,adjusted*(1-weight)+target*weight)
    return forecast,{"forecast_reference_periods":rows,
        "forecast_reference_energy_kwh":float(historic),
        "forecast_reference_weight":float(weight),
        "forecast_reference_bias_percent":float(bias*100),
        "forecast_reference_monthly_paid_eur":float(average("monthly_paid_eur")),
        "forecast_reference_energy_eur":float(average("energy_eur")),
        "forecast_reference_base_eur":float(average("base_eur")),
        "forecast_reference_other_costs_eur":float(average("other_costs_eur")),
        "forecast_reference_end_balance_eur":float(average("end_balance_eur"))}
