import os, json, re, io
from datetime import datetime
from urllib.parse import quote
from flask import Flask, request, jsonify, send_file, redirect, session
from supabase import create_client
from PIL import Image, ImageDraw

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "rpg_gestao_2027_chave_mestra")
supabase = create_client(os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY"))

@app.route('/manifest.json')
def manifest():
    return send_file('manifest.json', mimetype='application/manifest+json')

@app.route('/icon.png')
def icon_png():
    img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(10, 10), (246, 246)], radius=48, fill='#1C2536', outline='#28A745', width=10)
    draw.rounded_rectangle([(45, 34), (211, 48)], radius=6, fill='#28A745')
    draw.text((105, 115), 'RPG', fill='#FFFFFF')
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return send_file(buf, mimetype='image/png')

@app.route('/novo_servico', methods=['POST'])
def novo_servico():
    if session.get('perfil') != 'MASTER':
        return jsonify({"erro": "Acesso negado"}), 403
    d = request.json
    supabase.table("agendamentos").insert({
        "numero_os": d['numero_os'],
        "cliente": d['cliente'],
        "tipo": d['tipo'],
        "data": d['data'],
        "hora": d['hora'],
        "observacoes": d.get('observacoes', ''),
        "caminho_pdf": d.get('caminho_pdf', ''),
        "caminhos_layouts": json.dumps(d.get('caminhos_layouts', [])),
        "pasta_os": d.get('pasta_os', ''),
        "status_etapa": "AGUARDANDO DISTRIBUICAO"
    }).execute()
    return jsonify({"ok": True})
@app.route('/api/alertas')
def api_alertas():
    if 'user' not in session:
        return jsonify([])
    u, p = session['user'], session['perfil']
    rows = supabase.table("agendamentos").select("*").eq("concluido", 0).execute().data
    agora = datetime.now()
    res = []
    for r in rows:
        if p == 'OPERADOR' and r.get('operador_resp') and r['operador_resp'] != u:
            continue
        if p == 'MONTADOR' and r.get('montador_resp') != u:
            continue
        try:
            dt = datetime.strptime(f"{r['data']} {r['hora']}", "%d/%m/%Y %H:%M")
        except Exception:
            continue
        diff = (dt - agora).total_seconds()
        if diff <= 86400 or (p == 'MONTADOR' and r.get('montador_resp') == u) or (p == 'SUPERVISOR' and 'AGUARDANDO SUPERVISOR' in (r.get('status_etapa') or '')):
            res.append({'os': r['numero_os'], 'cliente': r['cliente'], 'status': r['status_etapa'], 'atrasado': diff <= 0, 'min': int(abs(diff)//60) if diff <= 0 else 0, 'hrs': round(diff/3600, 1) if diff > 0 else 0})
    return jsonify(res)

@app.route('/registrar_download', methods=['POST'])
def registrar_download():
    if 'user' not in session:
        return jsonify({"ok": False}), 403
    d = request.json
    oid, fn = d.get('oid'), d.get('fn')
    row = supabase.table("agendamentos").select("log_downloads").eq("id", oid).execute().data
    logs = json.loads(row[0]['log_downloads']) if (row and row[0].get('log_downloads')) else {}
    reg = f"{session['user']} ({datetime.now().strftime('%d/%m/%Y %H:%M')})"
    lst = logs.get(fn, [])
    if reg not in lst:
        lst.append(reg)
    logs[fn] = lst
    supabase.table("agendamentos").update({"log_downloads": json.dumps(logs)}).eq("id", oid).execute()
    return jsonify({"ok": True})

@app.route('/pasta/<int:oid>')
def ver_pasta_web(oid):
    if 'user' not in session:
        return redirect('/')
    rows = supabase.table("agendamentos").select("*").eq("id", oid).execute().data
    if not rows:
        return "OS nao encontrada", 404
    r = rows[0]
    try:
        logs = json.loads(r['log_downloads']) if r.get('log_downloads') else {}
    except Exception:
        logs = {}
    lays = json.loads(r['caminhos_layouts']) if r.get('caminhos_layouts') else []
    fotos = json.loads(r['fotos_execucao']) if r.get('fotos_execucao') else []
    arqs = []
    if r.get('caminho_pdf'):
        arqs.append((f"OS_{r['numero_os']}.pdf", r['caminho_pdf']))
    for i, u in enumerate(lays, 1):
        arqs.append((f"Layout_{i}", u))
    for i, u in enumerate(fotos, 1):
        arqs.append((f"Prova_{i}", u))
    perf = session.get('perfil')
    itens = ""
    for na, ua in arqs:
        ql = logs.get(na, [])
        bdl = f" <a href='{ua}' target='_blank' onclick=\"marcarDl({oid}, '{na}')\" class='btn {'br' if ql else 'bg'}'>{'Baixado (Baixar novamente)' if ql else 'Baixar Original'}</a>" if perf in ('MASTER','SUPERVISOR','OPERADOR') else ""
        iq = f" <span style='background:#e2e3e5;color:#111;padding:6px 10px;border-radius:4px;font-size:12px;font-weight:bold'>Baixado por: {', '.join(ql)}</span>" if (perf in ('MASTER','SUPERVISOR') and ql) else ""
        itens += f"<li style='margin:10px 0'><a href='{ua}' target='_blank' class='btn bb'>{na}</a>{bdl}{iq}</li>"
    return f"<!DOCTYPE html><html><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1'><style>body{{font-family:Arial;background:#f0f2f5;padding:15px}}.card{{background:#fff;padding:15px;border-radius:8px}}.btn{{padding:8px 14px;border-radius:5px;color:#fff;text-decoration:none;font-weight:bold;display:inline-block;margin-right:6px}}.bb{{background:#007bff}}.bg{{background:#28a745}}.br{{background:#dc3545}}.bd{{background:#343a40}}</style></head><body><div class='card'><h3>Arquivos no Google Drive - OS {r['numero_os']} ({r['cliente']})</h3><ul style='list-style:none;padding-left:0'>{itens or '<li>Nenhum arquivo.</li>'}</ul><br><a href='/' class='btn bd'>Voltar</a></div><script>function marcarDl(oid, fn){{fetch('/registrar_download',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{oid:oid,fn:fn}})}}).then(()=>setTimeout(()=>location.reload(),800))}}</script></body></html>"
HTML = """<!DOCTYPE html><html lang="pt-br"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Roda Producao Gestao</title><link rel="manifest" href="/manifest.json"><link rel="icon" href="/icon.png"><link rel="apple-touch-icon" href="/icon.png"><style>body{font-family:Arial;background:#f0f2f5;margin:0;padding:12px}.card{background:#fff;border-radius:8px;padding:15px;margin-bottom:12px;box-shadow:0 2px 4px rgba(0,0,0,.1)}.hdr{background:#1c1e21;color:#fff;padding:12px;border-radius:8px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center}.btn{padding:8px 12px;border:none;border-radius:5px;color:#fff;font-weight:bold;cursor:pointer;text-decoration:none;display:inline-block;margin:2px;font-size:13px}.bg{background:#28a745}.bb{background:#007bff}.br{background:#dc3545}.bo{background:#fd7e14}.bd{background:#343a40}.bz{background:#6c757d}input,select{padding:8px;border:1px solid #ccc;border-radius:4px;width:100%;box-sizing:border-box;margin-bottom:8px}.bdg{padding:4px 8px;border-radius:4px;font-size:12px;font-weight:bold;background:#e9ecef;color:#222}.al{background:#fff3cd;border-left:6px solid #ffc107;padding:10px;margin-bottom:10px;border-radius:5px}.at{background:#f8d7da;border-left:6px solid #dc3545;color:#721c24}</style></head><body>"""

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST' and 'login_nome' in request.form:
        u = supabase.table("usuarios").select("*").eq("nome", request.form['login_nome']).eq("senha", request.form['login_senha']).execute().data
        if u:
            session['user'], session['perfil'] = u[0]['nome'], u[0]['perfil']
            return redirect('/')
        return HTML + "<div class='card'><h3>Senha incorreta!</h3><a href='/' class='btn bd'>Voltar</a></div></body></html>"
    if 'user' not in session:
        users = supabase.table("usuarios").select("nome, perfil").order("id").execute().data
        opts = "".join([f"<option value='{u['nome']}'>{u['nome']} ({u['perfil']})</option>" for u in users])
        return HTML + f"<div class='card' style='max-width:400px;margin:40px auto'><h2>Roda Producao Gestao</h2><form method='POST'><label>Usuario:</label><select name='login_nome'>{opts}</select><label>Senha:</label><input type='password' name='login_senha' required><button type='submit' class='btn bg' style='width:100%'>ENTRAR</button></form></div></body></html>"
    user, perfil = session['user'], session['perfil']
    cel = any(x in request.headers.get('User-Agent','').lower() for x in ['android','iphone','ipad','mobile'])
    os_list = sorted(supabase.table("agendamentos").select("*").eq("concluido", 0).execute().data, key=lambda r: datetime.strptime(f"{r['data']} {r['hora']}", "%d/%m/%Y %H:%M"))
    todos_u = supabase.table("usuarios").select("*").order("id").execute().data
    ops = [u for u in todos_u if u['perfil'] == 'OPERADOR']
    mts = [u for u in todos_u if u['perfil'] == 'MONTADOR']
    h = HTML + f"<div class='hdr'><div><b>{user}</b> <span class='bdg'>{perfil}</span></div><div><button onclick='ativarSom()' class='btn bo'>Som</button><a href='/logout' class='btn br'>Sair</a></div></div><div id='pa'></div>"
    if perfil == 'MASTER':
        h += "<div style='display:flex;gap:6px;margin-bottom:14px;flex-wrap:wrap'><button id='tab_os' onclick=\"abrirAba('os')\" class='btn bb' style='font-size:14px;padding:10px 16px'>Acompanhamento de OS</button><button id='tab_novo' onclick=\"abrirAba('novo')\" class='btn bz' style='font-size:14px;padding:10px 16px'>Novo Servico (OS)</button><button id='tab_users' onclick=\"abrirAba('users')\" class='btn bz' style='font-size:14px;padding:10px 16px'>Cadastrar Usuarios</button></div>"
        lu = "".join([f"<li>{u['nome']} (<b>{u['perfil']}</b> - Senha: {u['senha']}) <a href='/del_user/{u['id']}' style='color:red'>[X]</a></li>" for u in todos_u if u['perfil'] != 'MASTER'])
        h += """<div id='sec_novo' class='card' style='display:none;border-top:4px solid #28a745'><h3>Agendar Novo Servico (OS)</h3><form id='form_os' onsubmit='enviarOSDrive(event)'><div style='display:grid;grid-template-columns:1fr 1fr;gap:8px'><div><label><b>N da OS:</b></label><input type='text' id='f_os' required></div><div><label><b>Cliente:</b></label><input type='text' id='f_cli' required></div><div><label><b>Servico:</b></label><input type='text' id='f_tip' required></div><div><label><b>Data Entrega:</b></label><input type='date' id='f_dat' required></div><div><label><b>Hora Entrega:</b></label><input type='time' id='f_hor' required></div><div><label><b>Observacoes:</b></label><input type='text' id='f_obs'></div></div><label><b>Anexar OS (PDF/JPEG):</b></label><input type='file' id='f_arq_os' accept='.pdf,.jpg,.jpeg,image/*'><label><b>Anexar Layouts Originais (Upload Direto Ultrarrapido):</b></label><input type='file' id='f_lays' multiple><button type='submit' id='btn_salvar_os' class='btn bg' style='width:100%;padding:10px'>AGENDAR SERVICO NO GOOGLE DRIVE</button></form></div>"""
        h += f"<div id='sec_users' class='card' style='display:none;border-top:4px solid #007bff'><h3>Cadastrar Novo Usuario</h3><form method='POST' action='/add_user'><input type='text' name='nome' placeholder='Nome' required><input type='text' name='senha' placeholder='Senha' required><select name='perfil'><option value='OPERADOR'>Operador de Producao</option><option value='MONTADOR'>Supervisor de Montagem</option><option value='SUPERVISOR'>Supervisor de Producao</option><option value='SUPERIOR'>Diretoria / Superior (Provas)</option></select><button type='submit' class='btn bb'>+ CADASTRAR</button></form><ul>{lu}</ul></div>"
    h += "<div id='sec_os'>"
    for r in os_list:
        if perfil == 'MONTADOR' and r.get('montador_resp') != user:
            continue
        lays = json.loads(r['caminhos_layouts']) if r.get('caminhos_layouts') else []
        fotos = json.loads(r['fotos_execucao']) if r.get('fotos_execucao') else []
        links = f"<a href='/pasta/{r['id']}' class='btn bz'>Abrir Pasta OS</a>" if ((not cel and perfil in ('MASTER','SUPERVISOR','OPERADOR')) or (cel and perfil in ('MASTER','SUPERVISOR'))) else ""
        if r.get('caminho_pdf'):
            links += f"<a href='{r['caminho_pdf']}' target='_blank' class='btn bb'>Ver OS</a>"
        for idx, l in enumerate(lays, 1):
            links += f"<a href='{l}' target='_blank' class='btn bd'>Layout {idx}</a>"
        lf = f"<div style='margin-top:8px'><b>Fotos Prova:</b> " + "".join([f"<a href='{f}' target='_blank' class='btn bg'>Foto {i}</a>" for i, f in enumerate(fotos, 1)]) + "</div>" if fotos and perfil in ('MASTER','SUPERIOR','SUPERVISOR') else ""
        ac = ""
        if perfil in ('MASTER','SUPERVISOR'):
            oo = "".join([f"<option value='{o['nome']}'>{o['nome']}</option>" for o in ops])
            om = "".join([f"<option value='{m['nome']}'>{m['nome']}</option>" for m in mts])
            ac += f"<form method='POST' action='/atribuir_op/{r['id']}' style='margin-top:6px'><select name='operador' style='width:auto;display:inline-block'>{oo}</select> <button type='submit' class='btn bo'>Enviar Operador</button></form><form method='POST' action='/atribuir_mt/{r['id']}' style='margin-top:4px'><select name='montador' style='width:auto;display:inline-block'>{om}</select> <button type='submit' class='btn bb'>Liberar Montador</button></form>"
        if perfil in ('OPERADOR','MASTER','SUPERVISOR'):
            ac += f"<a href='/etapa_op_ok/{r['id']}' class='btn bg'>Producao Concluida</a>"
        if perfil in ('MONTADOR','MASTER'):
            ac += f"<form onsubmit='enviarFotosDrive(event, {r['id']}, \"{r.get('pasta_os') or ''}\")' style='margin-top:8px;background:#f8f9fa;padding:8px;border-radius:5px'><label><b>Fotos Prova Execucao:</b></label><input type='file' id='f_prova_{r['id']}' accept='image/*' capture='environment' multiple required><button type='submit' id='btn_prova_{r['id']}' class='btn bg' style='width:100%'>Enviar Fotos e Concluir</button></form>"
        if perfil == 'MASTER':
            ac += f"<div style='margin-top:6px'><a href='/baixa_master/{r['id']}' class='btn br' onclick=\"return confirm('Baixa definitiva?')\">BAIXA MASTER</a></div>"
        h += f"<div class='card'><div style='display:flex;justify-content:space-between'><b>OS: {r['numero_os']} - {r['cliente']}</b><span class='bdg'>{r['status_etapa']}</span></div><p><b>Servico:</b> {r['tipo']} | <b>Prazo:</b> {r['data']} {r['hora']}<br><b>Op:</b> {r.get('operador_resp') or '-'} | <b>Mont:</b> {r.get('montador_resp') or '-'}</p><div>{links}</div>{lf}<div style='margin-top:6px'>{ac}</div></div>"
    h += """</div><script>
const CLIENT_ID='254253549630-igig8kp8f75g9fpebajvt6un7mqd0dpj'+'.apps.googleusercontent'+'.com';
const G_SCOPE='https://www.googleapis'+'.com/auth/drive.file';
const G_FILES='https://www.googleapis'+'.com/drive/v3/files';
const G_UPLOAD='https://www.googleapis'+'.com/upload/drive/v3/files?uploadType=resumable';
const MESES_N={'01':'01-Janeiro','02':'02-Fevereiro','03':'03-Marco','04':'04-Abril','05':'05-Maio','06':'06-Junho','07':'07-Julho','08':'08-Agosto','09':'09-Setembro','10':'10-Outubro','11':'11-Novembro','12':'12-Dezembro'};
let gToken=sessionStorage.getItem('g_token')||'';

function carregarScriptGoogle(){
    return new Promise((res,rej)=>{
        if(typeof google!=='undefined') return res();
        let s=document.createElement('script');
        s.src='https://accounts.google'+'.com/gsi/client';
        s.onload=res;
        s.onerror=()=>rej(new Error('Falha ao carregar biblioteca Google'));
        document.head.appendChild(s);
    });
}

async function pedirTokenGoogle(){
    if(gToken) return gToken;
    await carregarScriptGoogle();
    return new Promise((res,rej)=>{
        const client=google.accounts.oauth2.initTokenClient({
            client_id:CLIENT_ID,
            scope:G_SCOPE,
            callback:(resp)=>{
                if(resp.error) return rej(new Error(resp.error));
                gToken=resp.access_token;
                sessionStorage.setItem('g_token',gToken);
                res(gToken);
            }
        });
        client.requestAccessToken();
    });
}

async function pegarOuCriarPasta(nome, parentId, token){
    let q=encodeURIComponent(`name='${nome.replace(/'/g,"")}' and mimeType='application/vnd.google-apps.folder' and trashed=false`+(parentId?` and '${parentId}' in parents`:` and 'root' in parents`));
    let r=await fetch(G_FILES+'?q='+q,{headers:{Authorization:'Bearer '+token}});
    let d=await r.json();
    if(d.files && d.files.length>0) return d.files[0].id;
    let meta={name:nome,mimeType:'application/vnd.google-apps.folder'};
    if(parentId) meta.parents=[parentId];
    let c=await fetch(G_FILES,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(meta)});
    let cd=await c.json();
    return cd.id;
}

async function subirBinarioDrive(file, caminhoPastas, nomeFinal, token){
    let parentId=await pegarOuCriarPasta('RPG_SISTEMA_ONLINE', null, token);
    for(let part of caminhoPastas.split('/')){
        if(part) parentId=await pegarOuCriarPasta(part, parentId, token);
    }
    let init=await fetch(G_UPLOAD,{
        method:'POST',
        headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','X-Upload-Content-Type':file.type||'application/octet-stream','X-Upload-Content-Length':file.size},
        body:JSON.stringify({name:nomeFinal,parents:[parentId]})
    });
    let uploadUrl=init.headers.get('Location');
    let up=await fetch(uploadUrl,{method:'PUT',body:file});
    let fData=await up.json();
    await fetch(G_FILES+'/'+fData.id+'/permissions',{
        method:'POST',
        headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
        body:JSON.stringify({role:'reader',type:'anyone'})
    });
    return 'https://drive.'+'google.'+'com/uc?export=download&id='+fData.id;
}

async function enviarOSDrive(e){
    e.preventDefault();
    let btn=document.getElementById('btn_salvar_os'); btn.disabled=true; btn.innerText='Conectando ao Google Drive...';
    try{
        let token=await pedirTokenGoogle();
        let os_n=document.getElementById('f_os').value.trim(), cli=document.getElementById('f_cli').value.trim();
        let d_raw=document.getElementById('f_dat').value, p=d_raw.split('-'), dat=`${p[2]}/${p[1]}/${p[0]}`;
        let pasta=`${p[0]}/${MESES_N[p[1]]}/${p[2]}-${p[1]}-${p[0]}/OS_${os_n.replace(/[^a-zA-Z0-9]/g,'_')}_${cli.replace(/[^a-zA-Z0-9]/g,'_')}`;
        let url_os='', fo=document.getElementById('f_arq_os').files[0];
        if(fo){ btn.innerText='Enviando OS...'; url_os=await subirBinarioDrive(fo, pasta, `OS_${os_n}_${fo.name}`, token); }
        let lays=[], fls=document.getElementById('f_lays').files;
        for(let i=0;i<fls.length;i++){
            btn.innerText=`Enviando Layout ${i+1} de ${fls.length} (Alta Velocidade)...`;
            lays.push(await subirBinarioDrive(fls[i], pasta, `Layout_${i+1}_${fls[i].name}`, token));
        }
        btn.innerText='Salvando no sistema...';
        await fetch('/novo_servico',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({numero_os:os_n,cliente:cli,tipo:document.getElementById('f_tip').value.trim(),data:dat,hora:document.getElementById('f_hor').value,observacoes:document.getElementById('f_obs').value,caminho_pdf:url_os,caminhos_layouts:lays,pasta_os:pasta})});
        location.reload();
    }catch(err){gToken=''; sessionStorage.removeItem('g_token'); alert('Erro: '+err.message); btn.disabled=false; btn.innerText='AGENDAR SERVICO NO GOOGLE DRIVE';}
}

async function enviarFotosDrive(e, oid, pasta){
    e.preventDefault();
    let btn=document.getElementById('btn_prova_'+oid); btn.disabled=true; btn.innerText='Enviando fotos...';
    try{
        let token=await pedirTokenGoogle();
        let fls=document.getElementById('f_prova_'+oid).files, urls=[];
        let base=(pasta || ('OS_'+oid)) + '/Fotos_Execucao';
        for(let i=0;i<fls.length;i++) urls.push(await subirBinarioDrive(fls[i], base, `Prova_${Date.now()}_${i}_${fls[i].name}`, token));
        await fetch('/concluir_montagem/'+oid,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fotos:urls})});
        location.reload();
    }catch(err){gToken=''; sessionStorage.removeItem('g_token'); alert('Erro: '+err.message); btn.disabled=false; btn.innerText='Enviar Fotos e Concluir';}
}

function abrirAba(n){['os','novo','users'].forEach(a=>{let s=document.getElementById('sec_'+a),b=document.getElementById('tab_'+a);if(s)s.style.display=(a===n)?'block':'none';if(b)b.className=(a===n)?'btn bb':'btn bz'})}
let ctx=null;function ativarSom(){ctx=new(window.AudioContext||window.webkitAudioContext)();bipe();alert('Som ativado!')}
function bipe(){if(!ctx)return;let o=ctx.createOscillator();o.frequency.setValueAtTime(880,ctx.currentTime);o.connect(ctx.destination);o.start();o.stop(ctx.currentTime+.4)}
let ult=0;function chk(){fetch('/api/alertas').then(r=>r.json()).then(d=>{let b=document.getElementById('pa');if(!d.length){b.innerHTML='';return}let s='',u=false;d.forEach(a=>{if(a.atrasado)u=true;s+=`<div class='${a.atrasado?'al at':'al'}'><b>${a.atrasado?'ATRASADO ('+a.min+'m)':'Faltam '+a.hrs+'h'} - OS ${a.os} (${a.cliente})</b><br>${a.status}</div>`});b.innerHTML=s;if(Date.now()-ult>(u?1800000:7200000)){bipe();ult=Date.now()}})}setInterval(chk,15000);chk();
</script></body></html>"""
    return h

@app.route('/add_user', methods=['POST'])
def add_user():
    if session.get('perfil') == 'MASTER':
        try:
            supabase.table("usuarios").insert({"nome": request.form['nome'].strip(), "senha": request.form['senha'].strip(), "perfil": request.form['perfil']}).execute()
        except Exception:
            pass
    return redirect('/')

@app.route('/del_user/<int:uid>')
def del_user(uid):
    if session.get('perfil') == 'MASTER':
        supabase.table("usuarios").delete().eq("id", uid).neq("perfil", "MASTER").execute()
    return redirect('/')

@app.route('/atribuir_op/<int:oid>', methods=['POST'])
def atribuir_op(oid):
    op = request.form['operador']
    supabase.table("agendamentos").update({"operador_resp": op, "status_etapa": f"EM PRODUCAO ({op})"}).eq("id", oid).execute()
    return redirect('/')

@app.route('/etapa_op_ok/<int:oid>')
def etapa_op_ok(oid):
    supabase.table("agendamentos").update({"status_etapa": "PRODUCAO CONCLUIDA (Aguardando Supervisor)"}).eq("id", oid).execute()
    return redirect('/')

@app.route('/atribuir_mt/<int:oid>', methods=['POST'])
def atribuir_mt(oid):
    mt = request.form['montador']
    supabase.table("agendamentos").update({"montador_resp": mt, "status_etapa": f"PRONTO P/ ENTREGA ({mt})"}).eq("id", oid).execute()
    return redirect('/')

@app.route('/concluir_montagem/<int:oid>', methods=['POST'])
def concluir_montagem(oid):
    rows = supabase.table("agendamentos").select("fotos_execucao").eq("id", oid).execute().data
    if rows:
        fa = json.loads(rows[0]['fotos_execucao']) if rows[0].get('fotos_execucao') else []
        fa.extend(request.json.get('fotos', []))
        supabase.table("agendamentos").update({"fotos_execucao": json.dumps(fa), "status_etapa": "MONTAGEM CONCLUIDA (Aguardando Baixa Master)"}).eq("id", oid).execute()
    return jsonify({"ok": True})

@app.route('/baixa_master/<int:oid>')
def baixa_master(oid):
    if session.get('perfil') == 'MASTER':
        supabase.table("agendamentos").update({"concluido": 1, "status_etapa": "FINALIZADO"}).eq("id", oid).execute()
    return redirect('/')

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 5000)))
