"""Regenerate README illustrations from the real cards with fictional readings.

Optional development tool: Python Playwright and a local Chromium executable.
No Home Assistant connection, accounts or real source entities are used.
"""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def main():
    from playwright.sync_api import sync_playwright
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        raise RuntimeError('Chromium executable required')
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': 550, 'height': 1100}, device_scale_factor=2)
        for direction, name in [('consumption', 'verbrauch'), ('feed_in', 'einspeisung')]:
            for period in (False, True):
                page.goto('about:blank')
                page.set_content('''<style>body{margin:8px;font:14px Arial,sans-serif;background:#f8f8f8;color:#212121}ha-card{display:block;background:white;border:1px solid #ddd;border-radius:12px;--primary-text-color:#212121;--secondary-text-color:#555;--divider-color:#ddd;--primary-color:#008ab0;--card-background-color:white}ha-icon{display:inline-block;width:20px;height:20px;background:center/contain no-repeat url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='%234b6b8a' d='M5 4h2V2h2v2h6V2h2v2h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2m0 6v10h14V10z'/%3E%3C/svg%3E")}</style>''')
                page.add_script_tag(path=str(ROOT/'custom_components/verbrauchsmonitor/frontend/verbrauchsmonitor-card.js'))
                page.evaluate('''([direction,period])=>{
                    const feed=direction==='feed_in';
                    const base={meter_id:'demo',meter_name:feed?'Einspeisung – Beispiel':'Verbrauch – Beispiel',meter_status:'aktiv',meter_number:'DEMO-001',billing_period_start:'2026-01-01',billing_period_months:12,previous_consumption_reading:1000,previous_feed_in_reading:200,base_price_net:120,vat_rate:0,forecast_consumption_enabled:false,forecast_feed_in_enabled:false};
                    const states={};const add=(role,value,attrs={})=>{const id='sensor.demo_'+role;states[id]={entity_id:id,state:String(value),attributes:{...base,vm_role:role,...attrs}}};
                    const current=feed?3200:3400, opening=feed?200:1000, amount=feed?360:720, baseAmount=feed?0:100, paid=feed?300:900, rate=feed?12:30;
                    add(direction+'_counter',current);add(direction+'_gross_price',rate);
                    add(direction+'_balance',feed?amount-paid:paid-amount-baseAmount,{vm_balance_reconciled:true,vm_energy_amount:amount,vm_base_amount:baseAmount,vm_total_costs:amount+baseAmount,vm_advances:paid,vm_payments_total:paid,vm_annual_base_gross:120,vm_monthly_average:feed?32.05:73.01,vm_period_progress:{elapsed_percent:93.66,remaining_percent:6.34,months:11,elapsed_days:7.85,remaining_days:23.14},vm_energy_delta:current-opening,vm_current_reading:current,vm_gross_tariff_ct_kwh:rate,vm_credits:0,vm_extra_charges:0,vm_additional_payments:0,vm_corrections:0,monthly_advance_groups:[{from_month:'2026-01',to_month:'2026-10',monthly_amount:paid/10,total:paid,count:10}],vm_billing_period_start:'2026-01-01',vm_billing_period_end:'2026-12-31'});
                    const roles=['today','week','month','year'].map((suffix,i)=>{const role=direction+'_'+suffix;add(role,(feed?[3.5,26,112,3000]:[8.25,51,210,2400])[i],{unit_of_measurement:'kWh'});return role});
                    const card=document.createElement(period?'verbrauchsmonitor-period-card':'verbrauchsmonitor-billing-card');card.style.cssText='display:block;width:440px';document.body.append(card);
                    card.setConfig(period?{title:feed?'Einspeisung – Beispiel':'Verbrauch – Beispiel',meter_id:'demo',visible_values:roles,show_meter_selector:false}:{meter_id:'demo',direction});card.hass={locale:{language:'de'},states};
                }''',[direction,period])
                card=page.locator('verbrauchsmonitor-period-card' if period else 'verbrauchsmonitor-billing-card')
                assert 'Beispiel' in card.inner_text() and ('3.200,000' in card.inner_text() or '3.400,000' in card.inner_text() or period)
                card.screenshot(path=str(ROOT/'assets'/f'{"summenzaehler" if period else "zaehler"}-{name}.png'),animations='disabled')
        browser.close()


if __name__ == '__main__':
    main()
