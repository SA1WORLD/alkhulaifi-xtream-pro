import os,secrets,datetime,ipaddress,socket
from urllib.parse import urlsplit
from functools import wraps
import requests
from flask import Flask,request,session,redirect,abort,jsonify,Response,render_template_string,url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash,check_password_hash
app=Flask(__name__)
app.secret_key=os.environ.get('SECRET_KEY') or secrets.token_hex(32)
uri=os.environ.get('DATABASE_URL','sqlite:///panel.db').replace('postgres://','postgresql+psycopg://',1).replace('postgresql://','postgresql+psycopg://',1)
app.config.update(SQLALCHEMY_DATABASE_URI=uri,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=bool(os.getenv('RENDER')))
db=SQLAlchemy(app)
class Admin(db.Model):
 id=db.Column(db.Integer,primary_key=True); username=db.Column(db.String(100),unique=True); password=db.Column(db.Text)
class Line(db.Model):
 id=db.Column(db.Integer,primary_key=True); username=db.Column(db.String(100),unique=True); password=db.Column(db.Text); expires=db.Column(db.Date); enabled=db.Column(db.Boolean,default=True)
class Stream(db.Model):
 id=db.Column(db.Integer,primary_key=True); name=db.Column(db.String(250)); source=db.Column(db.Text); kind=db.Column(db.String(20)); category=db.Column(db.String(100)); mode=db.Column(db.String(20),default='direct')
with app.app_context():
 db.create_all()
 if not Admin.query.first() and os.getenv('ADMIN_PASSWORD'):
  db.session.add(Admin(username=os.getenv('ADMIN_USER','admin'),password=generate_password_hash(os.environ['ADMIN_PASSWORD']))); db.session.commit()
def guard(f):
 @wraps(f)
 def wrapped(*a,**kw):
  if not session.get('admin'): return redirect('/login')
  return f(*a,**kw)
 return wrapped
@app.before_request
def csrf():
 if request.method=='POST' and request.form.get('csrf')!=session.get('csrf','missing'): abort(403)
@app.route('/login',methods=['GET','POST'])
def login():
 session.setdefault('csrf',secrets.token_hex(24))
 if request.method=='POST':
  a=Admin.query.filter_by(username=request.form.get('username')).first()
  if a and check_password_hash(a.password,request.form.get('password','')):
   session.clear();session['admin']=a.id;session['csrf']=secrets.token_hex(24);return redirect('/')
  return 'Invalid login',401
 return render_template_string('''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ALKHULAIFI XTREAM PRO</title><style>*{box-sizing:border-box}body{margin:0;background:#243343;color:#344054;font:15px Arial;display:grid;place-items:center;min-height:100vh;padding:20px}main{background:white;width:min(420px,100%);padding:36px;border-radius:8px;border-top:5px solid #1685bc;box-shadow:0 12px 40px #0003}h1{font-size:24px;color:#243343}label{display:block;margin-top:18px}input,button{width:100%;padding:13px;margin-top:8px;border:1px solid #ccd5df;border-radius:4px;font:inherit}button{background:#1685bc;color:white;border:0;margin-top:24px;cursor:pointer}small{color:#667085}</style><main><small>ADMIN CONTROL PANEL / V2.0</small><h1>ALKHULAIFI XTREAM PRO</h1><form method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><label>Username<input name="username" autocomplete="username" required></label><label>Password<input name="password" type="password" autocomplete="current-password" required></label><button>Sign in</button></form></main></html>''')
@app.get('/health')
def health(): return {'status':'ok'}
@app.post('/logout')
def logout(): session.clear();return redirect('/login')
@app.route('/',methods=['GET','POST'])
@guard
def panel():
 if request.method=='POST':
  f=request.form; action=f.get('action')
  try:
   if action=='line': db.session.add(Line(username=f['username'],password=generate_password_hash(f['password']),expires=datetime.date.fromisoformat(f['expires']),enabled=True))
   elif action=='stream':
    if f['kind'] not in ('live','movie','series') or f['mode'] not in ('direct','proxy'): abort(400)
    if urlsplit(f['source']).scheme not in ('http','https'): abort(400)
    db.session.add(Stream(name=f['name'],source=f['source'],kind=f['kind'],category=f['category'],mode=f['mode']))
   elif action=='delete_stream': db.session.delete(db.get_or_404(Stream,int(f['id'])))
   elif action=='toggle':
    l=db.get_or_404(Line,int(f['id']));l.enabled=not l.enabled
   elif action=='renew': db.get_or_404(Line,int(f['id'])).expires=datetime.date.fromisoformat(f['expires'])
   elif action=='import':
    kind=f['kind']; mode=f['mode']
    if kind not in ('live','movie','series') or mode not in ('direct','proxy'): abort(400)
    name='Imported';category='Imported'
    for row in f['playlist'].splitlines()[:20000]:
     row=row.strip()
     if row.startswith('#EXTINF:'): name=row.rsplit(',',1)[-1]
     elif row.startswith(('http://','https://')): db.session.add(Stream(name=name[:250],source=row,kind=kind,category=category,mode=mode))
   db.session.commit()
  except (ValueError,KeyError): db.session.rollback();abort(400)
  except Exception: db.session.rollback();raise
  return redirect('/')
 return render_template_string(open(os.path.join(app.root_path,'panel.html')).read(),lines=Line.query.all(),streams=Stream.query.all())
def auth(u,p):
 l=Line.query.filter_by(username=u).first()
 if not l or not l.enabled or l.expires<datetime.date.today() or not check_password_hash(l.password,p or ''): abort(401)
 return l
def credentials():
 u=request.args.get('username','');p=request.args.get('password','');return auth(u,p),u,p
def playurl(s,u,p): return url_for('play',kind=s.kind,u=u,p=p,sid=s.id,_external=True)
@app.get('/player_api.php')
def api():
 l,u,p=credentials();a=request.args.get('action',''); rows=Stream.query.all()
 kinds={'get_live_streams':'live','get_vod_streams':'movie','get_series':'series','get_live_categories':'live','get_vod_categories':'movie','get_series_categories':'series'}
 if a in kinds:
  rows=[s for s in rows if s.kind==kinds[a]]; cats=sorted({s.category for s in rows})
  if a.endswith('categories'): return jsonify([{'category_id':str(i+1),'category_name':c,'parent_id':0} for i,c in enumerate(cats)])
  return jsonify([{'num':i+1,'name':s.name,'stream_id':s.id,'series_id':s.id,'category_id':str(cats.index(s.category)+1),'container_extension':'ts' if s.kind=='live' else 'mp4','stream_icon':'','direct_source':''} for i,s in enumerate(rows)])
 if a: return jsonify([])
 return jsonify(user_info={'username':u,'auth':1,'status':'Active','exp_date':str(int(datetime.datetime.combine(l.expires,datetime.time.max).timestamp())),'allowed_output_formats':['ts','m3u8']},server_info={'url':request.host.split(':')[0],'server_protocol':request.scheme,'port':request.environ.get('SERVER_PORT','443')})
@app.get('/get.php')
def playlist():
 _,u,p=credentials();out=['#EXTM3U']
 for s in Stream.query.all(): out.extend(['#EXTINF:-1 group-title="'+s.category.replace('"','').replace('\n','')+'",'+s.name.replace('\n',''),playurl(s,u,p)])
 return Response('\n'.join(out),mimetype='audio/x-mpegurl')
@app.get('/xmltv.php')
def epg(): credentials();return Response('<?xml version="1.0"?><tv></tv>',mimetype='application/xml')
@app.get('/<kind>/<u>/<p>/<int:sid>')
@app.get('/<kind>/<u>/<p>/<int:sid>.<ext>')
def play(kind,u,p,sid,ext=None):
 auth(u,p);s=db.get_or_404(Stream,sid)
 if s.kind!=kind: abort(404)
 if s.mode=='direct': return redirect(s.source)
 # Proxy only explicitly approved origin hosts; redirects disabled.
 host=urlsplit(s.source).hostname
 if host not in os.getenv('PROXY_ALLOWED_HOSTS','').split(','): abort(403)
 try:
  if any(not ipaddress.ip_address(x[4][0]).is_global for x in socket.getaddrinfo(host,None)): abort(403)
  r=requests.get(s.source,stream=True,timeout=(5,20),allow_redirects=False)
 except requests.RequestException: abort(502)
 if r.status_code!=200: r.close();abort(502)
 if 'mpegurl' in r.headers.get('Content-Type','').lower() or '.m3u8' in urlsplit(s.source).path: r.close();abort(415)
 def chunks():
  try: yield from r.iter_content(65536)
  finally: r.close()
 return Response(chunks(),content_type=r.headers.get('Content-Type','application/octet-stream'))
