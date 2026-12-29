"""Build the Teams app package: python teams/build_package.py https://your-app.example.com"""
import sys, uuid, zipfile
from pathlib import Path
from urllib.parse import urlparse

HERE=Path(__file__).parent

def build(url,output=HERE/'signalbridge-teams.zip'):
    parts=urlparse(url.rstrip('/'))
    if parts.scheme!='https' or not parts.hostname or parts.path or parts.query: raise ValueError('Give the HTTPS address of the app, such as https://signals.example.com')
    # The same address always gives the same id, so a rebuild updates the app.
    app_id=str(uuid.uuid5(uuid.NAMESPACE_URL,parts.geturl()))
    text=(HERE/'manifest.template.json').read_text()
    for key,value in {'APP_ID':app_id,'URL':parts.geturl(),'DOMAIN':parts.netloc}.items(): text=text.replace('{{'+key+'}}',value)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json',text)
        for icon in ('color.png','outline.png'): z.write(HERE/icon,icon)
    return output

if __name__=='__main__':
    if len(sys.argv)!=2: sys.exit(__doc__)
    try: print('Created',build(sys.argv[1]))
    except ValueError as e: sys.exit(str(e))
