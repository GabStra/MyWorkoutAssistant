"""One local vision request checks the installed projector path."""
from PIL import Image
from io import BytesIO
from base64 import b64encode
import requests
buf=BytesIO()
Image.new('RGB',(64,64),(255,0,0)).save(buf,format='PNG')
data='data:image/png;base64,'+b64encode(buf.getvalue()).decode()
content=[dict(type='image_url',image_url=dict(url=data)),dict(type='text',text='Name the solid color in this image. One English word.')]
r=requests.post('http://127.0.0.1:18934/v1/chat/completions',json=dict(messages=[dict(role='user',content=content)],max_tokens=12,temperature=0),timeout=120)
r.raise_for_status()
answer=r.json()['choices'][0]['message']['content'].strip()
print(answer)
assert 'red' in answer.lower()
