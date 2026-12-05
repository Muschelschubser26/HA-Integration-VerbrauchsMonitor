"""Generate the browser labels and native HA fallback from one button catalogue."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / 'custom_components/verbrauchsmonitor'


def synchronize(check=False):
    catalog = json.loads((ROOT / 'ui_buttons.json').read_text(encoding='utf-8'))
    assert set(catalog['labels']['de']) == set(catalog['labels']['en'])
    paths = [(ROOT / 'strings.json', 'de'), (ROOT / 'translations/de.json', 'de'), (ROOT / 'translations/en.json', 'en')]
    expected = {}
    for path, lang in paths:
        data = json.loads(path.read_text(encoding='utf-8'))
        for name, key in catalog['native_steps'].items():
            section, step = name.split('.')
            data[section]['step'][step]['submit'] = catalog['labels'][lang][key]
        expected[path] = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    js = ROOT / 'frontend/flow-navigation.mjs'
    expected[js] = re.sub(r'(?<=// BEGIN GENERATED BUTTON LABELS\n).*?(?=// END GENERATED BUTTON LABELS)',
                          'export const labels = ' + json.dumps(catalog['labels'], ensure_ascii=False, indent=2) + ';\n' +
                          'const primaryKeys = Object.freeze(' + json.dumps({name.split('.')[1]: key for name,key in catalog['native_steps'].items()}, indent=2) + ');\n',
                          js.read_text(encoding='utf-8'), flags=re.S)
    for path, content in expected.items():
        if check:
            if path.suffix == '.json':
                assert json.loads(path.read_text(encoding='utf-8')) == json.loads(content), path
            else:
                assert path.read_text(encoding='utf-8') == content, path
        else:
            path.write_text(content, encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    synchronize(parser.parse_args().check)
