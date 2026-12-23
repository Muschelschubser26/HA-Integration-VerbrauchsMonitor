"""Prepare repository upload groups from a verified project archive.

An upload group contains at most 100 files; .github is always separate.
This is a full repository snapshot, not an inferred diff against GitHub.
Compare the current remote tree before upload; tag only after successful CI.
"""
import argparse
import hashlib
import io
import re
from pathlib import Path, PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo


def write_members(target, members):
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, payload in members:
            info=ZipInfo(name,(2020,1,1,0,0,0))
            info.compress_type=ZIP_DEFLATED
            info.external_attr=0o100644<<16
            archive.writestr(info,payload)


def prepare(project, output):
    with ZipFile(project) as source:
        if source.testzip() is not None:
            raise ValueError("Corrupt project ZIP")
        names=sorted(info.filename for info in source.infolist() if not info.is_dir())
        if len(set(names))!=len(names) or any(PurePosixPath(n).is_absolute() or ".." in PurePosixPath(n).parts or "\\" in n for n in names):
            raise ValueError("Unsafe member path")
        groups=[]
        ordinary=[n for n in names if not n.startswith(".github/")]
        workflows=[n for n in names if n.startswith(".github/")]
        for prefix, rows in (("Upload",ordinary),("GitHub-separat",workflows)):
            for start in range(0,len(rows),100):
                part=rows[start:start+100]
                buffer=io.BytesIO()
                write_members(buffer,[(n,source.read(n)) for n in part])
                group=f"{prefix}-{start//100+1:02d}.zip"
                groups.append((group,buffer.getvalue(),part))
        revision=re.search(r"-((?:R)[0-9]{4})\.zip$",Path(project).name)
        commit_title="VerbrauchsMonitor "+(revision.group(1) if revision else "Release")
        report=["# GitHub-Upload – vollständiges Release-Paket",
                 "", "Vollständiger Snapshot, kein verifizierter GitHub-Diff. Vor dem Upload den aktuellen Repository-Stand vergleichen.",
                 "Keine manuellen Freigabedateien oder Schalter. Vor dem Tag müssen die automatischen Prüfungen auf dem Release-Branch erfolgreich sein.",
                 "Entpacke jede Gruppe separat. Die Pfade relativ zum Repository beibehalten; nicht die Gruppen-ZIP selbst hochladen.",
                 ".github separat über einen Weg hochladen, der versteckte Dateien und Workflow-Berechtigungen unterstützt.",
                 f"Vor Änderungen separaten Release-Branch anlegen; main unverändert lassen. Commit-Titel: {commit_title}.",
                 "Eventuelle alte Dateien nach echtem Remote-Vergleich gezielt entfernen. Insbesondere veraltete lose tests/docs oder eine alte scripts/accounting_release_status.json nicht mit übernehmen. Erst nach allen grünen Prüfungen zusammenführen und taggen.",
                 "",f"Projekt-SHA256: {hashlib.sha256(Path(project).read_bytes()).hexdigest()}",""]
        for group,_,part in groups:
            report.append(f"## {group}: {len(part)} Dateien")
            report.extend(f"- {name}" for name in part)
        write_members(output,[("UPLOAD-HINWEISE.md","\n".join(report).encode("utf-8"))]+[(g,b) for g,b,_ in groups])

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path);parser.add_argument("output",type=Path)
    args=parser.parse_args();prepare(args.project,args.output)
