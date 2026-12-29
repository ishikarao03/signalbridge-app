import json, sys, zipfile
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).parent.parent/'teams'))
from build_package import build

def test_package(tmp_path):
    with zipfile.ZipFile(build('https://signals.example.com/',tmp_path/'t.zip')) as z:
        assert sorted(z.namelist())==['color.png','manifest.json','outline.png']; m=json.loads(z.read('manifest.json'))
    assert m['staticTabs'][0]['contentUrl']=='https://signals.example.com/?host=teams' and m['validDomains']==['signals.example.com'] and '{{' not in json.dumps(m)
    with pytest.raises(ValueError): build('http://signals.example.com',tmp_path/'x.zip')

def test_page_can_load_in_teams(account):
    r=account('teams@example.com').get('/?host=teams')
    assert 'https://teams.microsoft.com' in r.headers['content-security-policy'] and 'prompt(' not in r.text
