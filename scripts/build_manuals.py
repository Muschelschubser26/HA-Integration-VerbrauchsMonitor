"""Generate both navigable PDF manuals from the same release metadata and content."""
from pathlib import Path
import re
import json
from datetime import date
from xml.sax.saxutils import escape
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph
from reportlab.lib.utils import ImageReader
from manual_content import DE, EN
from manual_fingerprint import write

ROOT=Path(__file__).resolve().parents[1]
INTEGRATION=ROOT/'custom_components/verbrauchsmonitor'
NAMES=('VerbrauchsMonitor-Bedienungsanleitung-DE.pdf','VerbrauchsMonitor-User-Manual-EN.pdf')
BLUE=HexColor('#07697F'); DARK=HexColor('#142E40'); GRAY=HexColor('#465A65'); LIGHT=HexColor('#DAE7EB')
W,H=A4; M=46


def generate(chapters, german, name, updated, *, draft=False):
    constants=dict(re.findall(r'^([A-Z_]+): Final = "([^"]+)"$',(INTEGRATION/'const.py').read_text(),re.M))
    version=json.loads((INTEGRATION/'manifest.json').read_text())['version']
    release=f'{version} | {constants["RELEASE_STAGE"]} | {constants["RELEASE_REVISION"]}'
    if draft:
        release += ' | ' + ('Arbeitsentwurf' if german else 'Working draft')
    label='Bedienungsanleitung' if german else 'User manual'
    toc='Inhaltsverzeichnis' if german else 'Contents'
    c=canvas.Canvas(str(ROOT/name),pagesize=A4,invariant=1,pageCompression=1)
    c.setTitle(f'VerbrauchsMonitor – {label} – {release}'); c.setAuthor('VerbrauchsMonitor'); c.setSubject(f'{release} | {updated}')
    body=ParagraphStyle('body',fontName='Helvetica',fontSize=12,leading=18,textColor=DARK)
    def paragraph(text,y,width=W-2*M):
        p=Paragraph(escape(text).replace("\n","<br/>"),body); _,height=p.wrap(width,1000);p.drawOn(c,M,y-height);return y-height-13
    def text(t,x,y,size=12,bold=False,color=DARK):
        c.setFillColor(color);c.setFont('Helvetica-Bold' if bold else 'Helvetica',size);c.drawString(x,y,t)
    def header(page, name, back=True):
        text('VERBRAUCHSMONITOR',M,H-31,10,True,BLUE);c.setStrokeColor(LIGHT);c.line(M,H-43,W-M,H-43)
        text(name,M,H-75,23,True);c.line(M,42,W-M,42)
        text(release,M,26,8.5,False,GRAY);c.setFillColor(GRAY);c.setFont('Helvetica',9);c.drawRightString(W-M,26,str(page))
        if back:
            t='Zum Inhaltsverzeichnis' if german else 'Back to contents';text(t,M,54,10,True,BLUE);c.linkRect('', 'toc',(M,49,M+150,65),relative=0,thickness=0)
    def bookmark(key,title,level=0):
        c.bookmarkPage(key,fit='XYZ',left=0,top=H,zoom=0);c.addOutlineEntry(title,key,level=level,closed=False)
    c.bookmarkPage('cover');c.addOutlineEntry(label,'cover',0)
    c.drawImage(str(ROOT/'assets/verbrauchsmonitor-banner.png'),M,H-230,width=W-2*M,height=(W-2*M)/3,mask='auto')
    text(label,M,H-292,35,True);text('VerbrauchsMonitor',M,H-330,24,False,BLUE);text(release,M,H-379,15,True)
    text(('Stand: ' if german else 'Updated: ')+updated,M,H-403,12,False,GRAY)
    paragraph('Lokale Stromverbrauchs-, Einspeise- und Abrechnungsübersicht für Home Assistant.' if german else 'Local electricity consumption, feed-in and billing overview for Home Assistant.',H-455)
    c.showPage()
    intro='Einführung' if german else 'Introduction';bookmark('intro',intro);header(2,intro)
    y=H-118
    for p in ([
        'VerbrauchsMonitor verbindet automatische oder manuelle Stromzähler mit Verträgen, Tarifen, Abschlägen, Buchungen und Prognosen. Alle Daten werden lokal verarbeitet. Die Integration sendet keine Telemetrie.',
        'Verbrauch und Einspeisung bleiben getrennt. Das Dashboard stellt den aktuellen Abrechnungsstand und Zeitraumsummen dar. Abrechnungen lassen sich lokal als PDF archivieren. Das ist eine eigene Übersicht, keine offizielle Lieferantenrechnung.',
        ('Arbeitsentwurf nach R0271, keine Freigabedokumentation. ' if draft else '')+'Diese Anleitung beschreibt den tatsächlichen Funktionsumfang des angegebenen Entwicklungsstands. In der Beta müssen die Werte in der eigenen HA-Installation überprüft werden. Die Grenzen sind im letzten Kapitel aufgeführt.',
        'Navigation: Klicke im folgenden Inhaltsverzeichnis auf ein Kapitel oder Unterkapitel. Die PDF-Lesezeichen ermöglichen denselben Direktzugriff. Auf jeder Inhaltsseite führt ein Link zurück zum Inhaltsverzeichnis.'
    ] if german else [
        'VerbrauchsMonitor connects automatic or manual electricity meters to contracts, tariffs, instalments, bookings and forecasts. All data is processed locally. The integration sends no telemetry.',
        'Consumption and feed-in remain separate. The dashboard shows the current settlement and calendar-period totals. Statements can be archived locally as PDFs. This is your own overview, not an official supplier invoice.',
        ('Working draft after R0271, not release documentation. ' if draft else '')+'This manual describes the actual capabilities of the stated release. In beta, verify the values in your own HA installation. Limitations are listed in the final chapter.',
        'Navigation: click a chapter or subsection in the following contents. PDF bookmarks provide the same direct access. Each content page has a link back to the contents.'
    ]): y=paragraph(p,y)
    c.showPage();bookmark('toc',toc);header(3,toc,False)
    y=H-110
    for i,(title,sections) in enumerate(chapters,1):
        page=i+3; key=f'ch{i}';text(f'{i:02d}  {title}',M,y,12,True,BLUE);c.setFont('Helvetica-Bold',11);c.drawRightString(W-M,y,str(page));c.linkRect('',key,(M,y-3,W-M,y+12),relative=0,thickness=0);y-=15
        for j,(sub,_) in enumerate(sections,1):
            text(sub,M+25,y,10.1,False,GRAY);c.setFont('Helvetica',10);c.drawRightString(W-M,y,str(page));c.linkRect('',f'{key}s{j}',(M+20,y-3,W-M,y+11),relative=0,thickness=0);y-=13
        y-=5
    if y<65: raise ValueError('Contents overflow')
    c.showPage()
    for i,(title,sections) in enumerate(chapters,1):
        key=f'ch{i}';bookmark(key,title);header(i+3,f'{i:02d}  {title}');y=H-112
        for j,(sub,content) in enumerate(sections,1):
            c.bookmarkHorizontalAbsolute(f'{key}s{j}',y+18);c.addOutlineEntry(sub,f'{key}s{j}',level=1,closed=False)
            text(sub,M,y,13.2,True,BLUE);y=paragraph(content,y-15)-13
        if i==10:
            image=ImageReader(str(ROOT/'assets/zaehler-verbrauch.png'));iw,ih=image.getSize();height=min(290,y-98);width=height*iw/ih
            c.drawImage(image,M,y-height,width=width,height=height,mask='auto');y-=height+13
            text('Fiktives Projektbeispiel (DE)' if german else 'Fictional project example (German UI)',M,y,9,False,GRAY);y-=19
        if i in (1,2,3,4,6,7,8,9,10,11,12):
            target={1:6,2:12,3:12,4:9,6:7,7:8,8:12,9:12,10:11,11:9,12:13}[i];t=('Siehe auch: ' if german else 'See also: ')+chapters[target-1][0]
            text(t,M,y,10,True,BLUE);c.linkRect('',f'ch{target}',(M,y-3,W-M,y+11),relative=0,thickness=0);y-=15
        if y<70: raise ValueError(f'Chapter overflow: {title}')
        c.showPage()
    c.save()

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--date',default=date.today().isoformat());parser.add_argument('--draft',action='store_true');args=parser.parse_args()
    date.fromisoformat(args.date)
    for chapters,german,name in [(DE,True,NAMES[0]),(EN,False,NAMES[1])]:generate(chapters,german,name,args.date,draft=args.draft)
    write(ROOT)
