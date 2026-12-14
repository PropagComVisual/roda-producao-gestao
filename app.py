import os, json, re, io
from datetime import datetime
from urllib.parse import quote
from flask import Flask, request, jsonify, send_file, redirect, session
from supabase import create_client
from PIL import Image, ImageDraw

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "rpg_gestao_2027_chave_mestra")
supabase = create_client(os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY"))

agora_str = lambda: datetime.now().strftime("%d/%m/%Y %H:%M")

def reg_mov(oid, texto, status_novo=None, extra=None):
    rows = supabase.table("agendamentos").select("historico_movimentos").eq("id", oid).execute().data
    hist = json.loads(rows[0]['historico_movimentos']) if (rows and rows[0].get('historico_movimentos')) else []
    hist.append(f"[{agora_str()}] {texto}")
    upd = {"historico_movimentos": json.dumps(hist)}
    if status_novo:
        upd["status_etapa"] = status_novo
    if extra:
        upd.update(extra)
    supabase.table("agendamentos").update(upd).eq("id", oid).execute()

def registrar_pontos(usuario, perfil, num_os, etapa, data_prazo, hora_prazo):
    try:
        dt_p = datetime.strptime(f"{data_prazo} {hora_prazo}", "%d/%m/%Y %H:%M")
        no_prazo = datetime.now() <= dt_p
    except Exception:
        no_prazo = True
    pts = 100 if no_prazo else 50
    sem = datetime.now().strftime("%Y-S%W")
    supabase.table("pontuacoes").insert({
        "usuario": usuario, "perfil": perfil, "numero_os": num_os,
        "etapa": etapa, "pontos": pts, "no_prazo": no_prazo,
        "data_registro": agora_str(), "semana_ref": sem
    }).execute()
    return pts, no_prazo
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
    hist = [f"[{agora_str()}] OS criada por {session['user']} (Master)"]
    supabase.table("agendamentos").insert({
        "numero_os": d['numero_os'], "cliente": d['cliente'], "tipo": d['tipo'],
        "data": d['data'], "hora": d['hora'], "observacoes": d.get('observacoes', ''),
        "processos_os": d.get('processos_os', ''), "caminho_pdf": d.get('caminho_pdf', ''),
        "caminhos_layouts": json.dumps(d.get('caminhos_layouts', [])),
        "pasta_os": d.get('pasta_os', ''), "status_etapa": "CRIADA PELO MASTER",
        "historico_movimentos": json.dumps(hist)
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
        if p == 'SUPERVISOR':
            peds = json.loads(r['pedidos_operador']) if r.get('pedidos_operador') else []
            for pd in peds:
                if pd.get('status') == 'PENDENTE':
                    res.append({'os': r['numero_os'], 'cliente': r['cliente'], 'status': f"PEDIDO MATERIAL ({pd['operador']}): {pd['itens']}", 'atrasado': True, 'min': 0, 'hrs': 0})
        try:
            dt = datetime.strptime(f"{r['data']} {r['hora']}", "%d/%m/%Y %H:%M")
        except Exception:
            continue
        diff = (dt - agora).total_seconds()
        if diff <= 86400 or (p == 'MONTADOR' and r.get('montador_resp') == u) or (p == 'SUPERVISOR' and ('ENCAMINHADA' in (r.get('status_etapa') or '') or 'CONCLUIDA' in (r.get('status_etapa') or ''))):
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
    reg = f"{session['user']} ({agora_str()})"
    lst = logs.get(fn, [])
    if reg not in lst:
        lst.append(reg)
    logs[fn] = lst
    supabase.table("agendamentos").update({"log_downloads": json.dumps(logs)}).eq("id", oid).execute()
    reg_mov(oid, f"Arquivo '{fn}' baixado por {session['user']}")
    return jsonify({"ok": True})

@app.route('/requisicao/<int:oid>/<int:idx>')
def ver_requisicao(oid, idx):
    if 'user' not in session:
        return redirect('/')
    rows = supabase.table("agendamentos").select("*").eq("id", oid).execute().data
    if not rows:
        return "Nao encontrada", 404
    r = rows[0]
    reqs = json.loads(r['requisicoes_material']) if r.get('requisicoes_material') else []
    if idx >= len(reqs):
        return "Requisicao invalida", 404
    rq = reqs[idx]
    return f"<!DOCTYPE html><html><head><meta charset='UTF-8'><title>Requisicao Material - OS {r['numero_os']}</title><style>body{{font-family:Arial;padding:30px;max-width:700px;margin:auto}}.box{{border:2px solid #000;padding:20px}}@media print{{.no-print{{display:none}}}}</style></head><body><div class='box'><h2>REQUISICAO DE MATERIAL - PRODUCAO</h2><p><b>OS:</b> {r['numero_os']} | <b>Cliente:</b> {r['cliente']}<br><b>Solicitante:</b> {rq['autor']} | <b>Data/Hora:</b> {rq['data']}</p><hr><h3>Materiais / Insumos Solicitados:</h3><pre style='font-size:15px;white-space:pre-wrap'>{rq['itens']}</pre><hr><p style='margin-top:40px'>_____________________________________<br>Assinatura Supervisor / Almoxarifado</p></div><br><button onclick='window.print()' class='no-print' style='padding:10px 20px;background:#28a745;color:#fff;border:none;font-weight:bold;cursor:pointer'>IMPRIMIR REQUISICAO</button> <a href='/' class='no-print' style='padding:10px 20px;background:#333;color:#fff;text-decoration:none'>Voltar</a></body></html>"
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
    reqs = json.loads(r['requisicoes_material']) if r.get('requisicoes_material') else []
    arqs = []
    if r.get('caminho_pdf'):
        arqs.append((f"OS_{r['numero_os']}", r['caminho_pdf'], 1))
    for i, u in enumerate(lays, 1):
        arqs.append((f"Arquivo_{i}", u, 0))
    itens = ""
    base_prev = "https://drive." + "google." + "com/file/d/"
    base_uc = "https://drive." + "google." + "com/uc?export=view&id="
    for na, ua, eh_os in arqs:
        partes = ua.split('|')
        u_orig = partes[0]
        u_prev = partes[1] if len(partes) > 1 else ""
        if u_prev:
            fid_p = u_prev.split('id=')[-1] if 'id=' in u_prev else ''
            url_vis = f"{base_uc}{fid_p}" if fid_p else u_prev
        else:
            fid = u_orig.split('id=')[-1] if 'id=' in u_orig else ''
            url_vis = f"{base_prev}{fid}/preview" if fid else u_orig
        ql = logs.get(na, [])
        iq = f" <span style='background:#e2e3e5;color:#111;padding:6px 10px;border-radius:4px;font-size:12px;font-weight:bold'>Baixado por: {', '.join(ql)}</span>" if ql else ""
        itens += f"<li style='margin:10px 0'><button onclick=\"abrirPreview('{url_vis}','{na}', {1 if u_prev else 0}, {eh_os})\" class='btn bb'>Preview: {na}</button>{iq}</li>"
    for idx, rq in enumerate(reqs):
        itens += f"<li style='margin:10px 0'><a href='/requisicao/{oid}/{idx}' target='_blank' class='btn bo'>Requisicao Material #{idx+1} ({rq['data']}) - Imprimir</a></li>"
    return f"<!DOCTYPE html><html><head><meta charset='UTF-8'><meta name='viewport' content='width=device-width,initial-scale=1'><style>body{{font-family:Arial;background:#f0f2f5;padding:15px}}.card{{background:#fff;padding:15px;border-radius:8px}}.btn{{padding:8px 14px;border:none;border-radius:5px;color:#fff;text-decoration:none;font-weight:bold;display:inline-block;margin-right:6px;cursor:pointer}}.bb{{background:#007bff}}.bo{{background:#fd7e14}}.br{{background:#dc3545}}.bd{{background:#343a40}}</style></head><body><div class='card'><h3>Visualizacao Rapida (Preview) - OS {r['numero_os']} ({r['cliente']})</h3><ul style='list-style:none;padding-left:0'>{itens or '<li>Nenhum arquivo.</li>'}</ul><br><a href='/' class='btn bd'>Voltar</a></div><div id='modalPrev' style='display:none;position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,.9);z-index:999;padding:10px;box-sizing:border-box'><div style='background:#fff;border-radius:8px;height:100%;display:flex;flex-direction:column'><div style='padding:10px;background:#1c1e21;color:#fff;display:flex;justify-content:space-between;align-items:center'><b id='titPrev'>Preview</b><div><button onclick='girarPrev()' class='btn bb'>Girar 90°</button><button onclick=\"document.getElementById('modalPrev').style.display='none'\" class='btn br'>Fechar X</button></div></div><div id='boxPrev' style='flex:1;overflow:auto;display:flex;justify-content:center;align-items:center;background:#222;position:relative'></div></div></div><script>let ang=0;function aplicarGiro(){{let el=document.getElementById('alvoPrev');if(!el)return;if(ang%180!==0){{el.style.width='82vh';el.style.height='88vw';el.style.transform='rotate('+ang+'deg)';}}else{{el.style.width='100%';el.style.height='100%';el.style.transform='rotate('+ang+'deg)';}}}}function girarPrev(){{ang=(ang+90)%360;aplicarGiro();}}function abrirPreview(u,t,isImg,ehOs){{document.getElementById('titPrev').innerText=t;ang=ehOs?90:0;let b=document.getElementById('boxPrev');b.innerHTML=isImg?`<img id='alvoPrev' src='${{u}}' style='max-width:100%;max-height:100%;object-fit:contain;transition:.2s'>`:`<iframe id='alvoPrev' src='${{u}}' style='width:100%;height:100%;border:none;transition:.2s'></iframe>`;document.getElementById('modalPrev').style.display='block';setTimeout(aplicarGiro,50);}}</script></body></html>"
HTML = """<!DOCTYPE html><html lang="pt-br"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Roda Producao Gestao</title><link rel="manifest" href="/manifest.json"><link rel="icon" href="/icon.png"><link rel="apple-touch-icon" href="/icon.png"><style>body{font-family:Arial;background:#f0f2f5;margin:0;padding:12px}.card{background:#fff;border-radius:8px;padding:15px;margin-bottom:12px;box-shadow:0 2px 4px rgba(0,0,0,.1)}.hdr{background:#1c1e21;color:#fff;padding:12px;border-radius:8px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center}.btn{padding:8px 12px;border:none;border-radius:5px;color:#fff;font-weight:bold;cursor:pointer;text-decoration:none;display:inline-block;margin:2px;font-size:13px}.bg{background:#28a745}.bb{background:#007bff}.br{background:#dc3545}.bo{background:#fd7e14}.bd{background:#343a40}.bz{background:#6c757d}input,select,textarea{padding:8px;border:1px solid #ccc;border-radius:4px;width:100%;box-sizing:border-box;margin-bottom:8px}.bdg{padding:4px 8px;border-radius:4px;font-size:12px;font-weight:bold;background:#e9ecef;color:#222}.al{background:#fff3cd;border-left:6px solid #ffc107;padding:10px;margin-bottom:10px;border-radius:5px}.at{background:#f8d7da;border-left:6px solid #dc3545;color:#721c24}.chk-bar{display:flex;flex-wrap:wrap;gap:4px;margin:8px 0;padding:8px;background:#f8f9fa;border-radius:6px}.chk-item{padding:4px 8px;border-radius:4px;font-size:11px;font-weight:bold}.chk-ok{background:#d4edda;color:#155724;border:1px solid #c3e6cb}.chk-no{background:#e9ecef;color:#6c757d}.hist-box{background:#f1f3f5;padding:8px;border-radius:5px;font-size:12px;max-height:110px;overflow-y:auto;margin-top:8px}</style></head><body>"""

def montar_checklist(r):
    st = (r.get('status_etapa') or '').upper()
    hist_txt = " ".join(json.loads(r['historico_movimentos']) if r.get('historico_movimentos') else []).upper()
    etapas = [
        ("1. Criada Master", True),
        ("2. Encam. Supervisor", "SUPERVISOR" in hist_txt),
        ("3. Recebida Sup.", "RECEBIDA PELO SUPERVISOR" in hist_txt),
        ("4. Em Producao", "OPERADOR" in hist_txt or "PRODUCAO" in st),
        ("5. Prod. Concluida", "PRODUCAO CONCLUIDA" in hist_txt or "PRODUCAO CONCLUIDA" in st),
        ("6. Liberada Entrega", "MONTADOR" in hist_txt or "ENTREGA" in st),
        ("7. Fotos/Protocolo", "PROTOCOLO" in hist_txt or "MONTAGEM CONCLUIDA" in st),
        ("8. Baixa Master", r.get('concluido') == 1)
    ]
    out = "<div class='chk-bar'>"
    for nome, ok in etapas:
        out += f"<span class='chk-item {'chk-ok' if ok else 'chk-no'}'>{'[OK] ' if ok else '[ ] '}{nome}</span>"
    return out + "</div>"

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
    elogio = session.pop('elogio', None)
    todos_os = supabase.table("agendamentos").select("*").execute().data
    ativas = sorted([r for r in todos_os if r.get('concluido') == 0], key=lambda r: datetime.strptime(f"{r['data']} {r['hora']}", "%d/%m/%Y %H:%M"))
    concluidas = [r for r in todos_os if r.get('concluido') == 1]
    todos_u = supabase.table("usuarios").select("*").order("id").execute().data
    ops = [u for u in todos_u if u['perfil'] == 'OPERADOR']
    mts = [u for u in todos_u if u['perfil'] == 'MONTADOR']
    sups = [u for u in todos_u if u['perfil'] == 'SUPERVISOR']
    h = HTML + f"<div class='hdr'><div><b>{user}</b> <span class='bdg'>{perfil}</span></div><div><button onclick='ativarSom()' class='btn bo'>Som</button><a href='/logout' class='btn br'>Sair</a></div></div><div id='pa'></div>"
    if elogio:
        h += f"<div class='card' style='background:#d4edda;border-left:6px solid #28a745;color:#155724'><b>PARABENS!</b> {elogio}</div>"
    h += "<div style='display:flex;gap:6px;margin-bottom:14px;flex-wrap:wrap'><button id='tab_os' onclick=\"abrirAba('os')\" class='btn bb' style='font-size:14px;padding:10px 16px'>OS em Andamento</button>"
    if perfil == 'MASTER':
        h += "<button id='tab_novo' onclick=\"abrirAba('novo')\" class='btn bz' style='font-size:14px;padding:10px 16px'>+ Novo Servico (OS)</button><button id='tab_users' onclick=\"abrirAba('users')\" class='btn bz' style='font-size:14px;padding:10px 16px'>Usuarios</button>"
    h += "<button id='tab_conc' onclick=\"abrirAba('conc')\" class='btn bz' style='font-size:14px;padding:10px 16px'>Servicos Concluidos (Por Mes)</button><button id='tab_rank' onclick=\"abrirAba('rank')\" class='btn bz' style='font-size:14px;padding:10px 16px'>Pontuacao & Bonus Semanal</button></div>"
    if perfil == 'MASTER':
        lu = "".join([f"<li>{u['nome']} (<b>{u['perfil']}</b> - Senha: {u['senha']}) <a href='/del_user/{u['id']}' style='color:red'>[X]</a></li>" for u in todos_u if u['perfil'] != 'MASTER'])
        h += """<div id='sec_novo' class='card' style='display:none;border-top:4px solid #28a745'><h3>Agendar Novo Servico (OS)</h3><form id='form_os' onsubmit='enviarOSDrive(event)'><div style='display:grid;grid-template-columns:1fr 1fr;gap:8px'><div><label><b>N da OS:</b></label><input type='text' id='f_os' required></div><div><label><b>Cliente:</b></label><input type='text' id='f_cli' required></div><div><label><b>Servico:</b></label><input type='text' id='f_tip' required></div><div><label><b>Data Entrega:</b></label><input type='date' id='f_dat' required></div><div><label><b>Hora Entrega:</b></label><input type='time' id='f_hor' required></div><div><label><b>Observacoes:</b></label><input type='text' id='f_obs'></div></div><div style='background:#f8f9fa;padding:10px;border-radius:6px;margin-bottom:8px'><b>Processos / Setores da OS:</b><br><label style='margin-right:10px'><input type='checkbox' name='proc' value='Impressao Digital' style='width:auto'> Impressao Digital</label><label style='margin-right:10px'><input type='checkbox' name='proc' value='Impressao UV/Plotter' style='width:auto'> Impressao UV/Plotter</label><label style='margin-right:10px'><input type='checkbox' name='proc' value='Corte/Router/Laser' style='width:auto'> Corte/Router/Laser</label><label style='margin-right:10px'><input type='checkbox' name='proc' value='Serralheria/Estrutura' style='width:auto'> Serralheria/Estrutura</label><label style='margin-right:10px'><input type='checkbox' name='proc' value='Acabamento/Laminacao' style='width:auto'> Acabamento/Laminacao</label><label><input type='checkbox' name='proc' value='Instalacao/Montagem' style='width:auto'> Instalacao/Montagem</label></div><label><b>Anexar OS (PDF/JPEG):</b></label><input type='file' id='f_arq_os' accept='.pdf,.jpg,.jpeg,image/*'><label><b>Anexar Arquivos Originais (CorelDRAW .cdr, PDF, JPEG, PNG):</b></label><input type='file' id='f_lays' accept='.cdr,.pdf,.jpg,.jpeg,.png,.ai,.eps,.psd,*' multiple><button type='submit' id='btn_salvar_os' class='btn bg' style='width:100%;padding:10px'>AGENDAR SERVICO NO GOOGLE DRIVE</button></form></div>"""
        h += f"<div id='sec_users' class='card' style='display:none;border-top:4px solid #007bff'><h3>Cadastrar Novo Usuario</h3><form method='POST' action='/add_user'><input type='text' name='nome' placeholder='Nome' required><input type='text' name='senha' placeholder='Senha' required><select name='perfil'><option value='OPERADOR'>Operador de Producao</option><option value='MONTADOR'>Supervisor de Montagem</option><option value='SUPERVISOR'>Supervisor de Producao</option><option value='SUPERIOR'>Diretoria / Superior</option></select><button type='submit' class='btn bb'>+ CADASTRAR</button></form><ul>{lu}</ul></div>"
    h += "<div id='sec_os'>"
    base_wa = "https://api." + "whatsapp." + "com/send?phone=55"
    for r in ativas:
        if perfil == 'MONTADOR' and r.get('montador_resp') != user:
            continue
        lays = json.loads(r['caminhos_layouts']) if r.get('caminhos_layouts') else []
        fotos = json.loads(r['fotos_execucao']) if r.get('fotos_execucao') else []
        hist = json.loads(r['historico_movimentos']) if r.get('historico_movimentos') else []
        peds = json.loads(r['pedidos_operador']) if r.get('pedidos_operador') else []
        reqs = json.loads(r['requisicoes_material']) if r.get('requisicoes_material') else []
        ent = json.loads(r['dados_entrega']) if r.get('dados_entrega') else {}
        prot = json.loads(r['protocolo_entrega']) if r.get('protocolo_entrega') else {}
        links = f"<a href='/pasta/{r['id']}' class='btn bz'>Abrir Pasta & Preview</a>"
        if r.get('caminho_pdf'):
            u_os = r['caminho_pdf'].split('|')[0]
            links += f"<a href='{u_os}' target='_blank' onclick=\"marcarDl({r['id']},'OS_{r['numero_os']}')\" class='btn bg'>Baixar OS</a>"
        for idx, l in enumerate(lays, 1):
            u_arq = l.split('|')[0]
            links += f"<a href='{u_arq}' target='_blank' onclick=\"marcarDl({r['id']},'Arquivo_{idx}')\" class='btn bg'>Baixar Arquivo {idx}</a>"
        lf = f"<div style='margin-top:8px'><b>Fotos Prova:</b> " + "".join([f"<a href='{f}' target='_blank' class='btn bg'>Foto {i}</a>" for i, f in enumerate(fotos, 1)]) + "</div>" if fotos and perfil in ('MASTER','SUPERIOR','SUPERVISOR') else ""
        chk_html = montar_checklist(r) if perfil in ('MASTER','SUPERIOR','SUPERVISOR') else ""
        ent_box = f"<div style='background:#e7f3ff;padding:8px;border-radius:5px;margin-top:6px'><b>Dados Entrega/Montagem:</b> {ent.get('endereco','')} | <b>Contato:</b> {ent.get('contato','')} <a href='{ent.get('maps','#')}' target='_blank' class='btn bb'>Abrir Google Maps</a></div>" if ent.get('endereco') else ""
        prot_box = ""
        if prot.get('recebedor'):
            tel_limpo = "".join(filter(str.isdigit, prot.get('tel','')))
            msg_p = quote(f"PROTOCOLO DE ENTREGA - OS {r['numero_os']} ({r['cliente']})\nRecebido por: {prot['recebedor']} ({prot.get('tel','')})\nHorario: {prot.get('horario','')}\nItens Entregues: {prot.get('itens','')}\nFotos Prova: {len(fotos)} anexadas no Drive.")
            prot_box = f"<div style='background:#d4edda;padding:8px;border-radius:5px;margin-top:6px'><b>Protocolo Entrega:</b> Recebido por {prot['recebedor']} em {prot.get('horario','')} | Itens: {prot.get('itens','')}<br><a href='{base_wa}{tel_limpo}&text={msg_p}' target='_blank' class='btn bg'>Enviar Protocolo WhatsApp</a> <a href='mailto:{prot.get('email','')}?subject=Protocolo%20Entrega%20OS%20{r['numero_os']}&body={msg_p}' class='btn bb'>Enviar por E-mail</a></div>"
        ped_box = ""
        if peds and perfil in ('SUPERVISOR','MASTER','OPERADOR'):
            ped_box = "<div style='background:#fff3cd;padding:8px;border-radius:5px;margin-top:6px'><b>Pedidos de Material (Operador):</b><ul>" + "".join([f"<li>[{p['data']}] <b>{p['operador']}:</b> {p['itens']} ({p['status']})</li>" for p in peds]) + "</ul></div>"
        ac = ""
        if perfil == 'MASTER':
            osup = "".join([f"<option value='{s['nome']}'>{s['nome']}</option>" for s in sups]) or "<option value='Supervisor'>Supervisor</option>"
            ac += f"<form method='POST' action='/encaminhar_sup/{r['id']}' style='margin-top:6px'><select name='supervisor' style='width:auto;display:inline-block'>{osup}</select> <button type='submit' class='btn bo'>Encaminhar p/ Supervisor</button></form>"
        if perfil == 'SUPERVISOR':
            ac += f"<a href='/receber_sup/{r['id']}' class='btn bb'>Receber OS do Master</a> "
            ac += f"<a href='/receber_retorno_op/{r['id']}' class='btn bo'>Confirmar Retorno Producao</a>"
            ac += f"<form method='POST' action='/gerar_requisicao/{r['id']}' style='margin-top:6px;background:#f8f9fa;padding:8px;border-radius:5px'><b>Requisicao de Material (Producao):</b><textarea name='itens' rows='2' placeholder='Descreva lonas, adesivos, chapas, tintas...' required></textarea><button type='submit' class='btn bo'>Salvar Requisicao & Gerar Impressao</button></form>"
        if reqs and perfil in ('SUPERVISOR','MASTER'):
            ac += "<div style='margin-top:4px'>" + "".join([f"<a href='/requisicao/{r['id']}/{i}' target='_blank' class='btn bd'>Imprimir Requisicao #{i+1}</a>" for i in range(len(reqs))]) + "</div>"
        if perfil in ('MASTER','SUPERVISOR'):
            oo = "".join([f"<option value='{o['nome']}'>{o['nome']}</option>" for o in ops])
            om = "".join([f"<option value='{m['nome']}'>{m['nome']}</option>" for m in mts])
            ac += f"<form method='POST' action='/atribuir_op/{r['id']}' style='margin-top:6px'><select name='operador' style='width:auto;display:inline-block'>{oo}</select> <button type='submit' class='btn bo'>Encaminhar Operador</button></form>"
            ac += f"<form method='POST' action='/atribuir_mt/{r['id']}' style='margin-top:6px;background:#eef6ff;padding:8px;border-radius:5px'><b>Liberar Entrega / Montagem:</b><br><select name='montador' style='width:auto;display:inline-block'>{om}</select><input type='text' name='endereco' placeholder='Endereco completo entrega/montagem' required><input type='text' name='maps' placeholder='Link Google Maps'><input type='text' name='contato' placeholder='Nome e Telefone de quem recebe' required><button type='submit' class='btn bb'>Liberar Entrega/Montagem</button></form>"
        if perfil == 'OPERADOR':
            ac += f"<a href='/etapa_op_ok/{r['id']}' class='btn bg'>Concluir Producao & Devolver Supervisor</a>"
            ac += f"<form method='POST' action='/pedir_material/{r['id']}' style='margin-top:6px;background:#fff8e1;padding:8px;border-radius:5px'><input type='text' name='itens' placeholder='Solicitar material/insumo ao Supervisor...' required><button type='submit' class='btn bo'>Pedir Material ao Supervisor</button></form>"
        if perfil in ('MONTADOR','MASTER'):
            ac += f"<form onsubmit='enviarProtocoloDrive(event, {r['id']}, \"{r.get('pasta_os') or ''}\")' style='margin-top:8px;background:#f8f9fa;padding:8px;border-radius:5px'><b>Protocolo de Entrega & Camera (Celular):</b><input type='text' id='rec_nome_{r['id']}' placeholder='Nome de quem recebeu o material' required><input type='text' id='rec_tel_{r['id']}' placeholder='WhatsApp Recebedor (DDD+Numero)' required><input type='email' id='rec_email_{r['id']}' placeholder='E-mail Recebedor (opcional)'><input type='text' id='rec_itens_{r['id']}' placeholder='Itens entregues / instalados' required><label><b>Abrir Camera / Anexar Fotos Prova:</b></label><input type='file' id='f_prova_{r['id']}' accept='image/*' capture='environment' multiple required><button type='submit' id='btn_prova_{r['id']}' class='btn bg' style='width:100%'>Salvar Fotos no Drive & Gerar Protocolo</button></form>"
        if perfil == 'MASTER':
            ac += f"<div style='margin-top:6px'><a href='/baixa_master/{r['id']}' class='btn br' onclick=\"return confirm('Baixa definitiva e arquivar?')\">BAIXA MASTER DEFINITIVA</a></div>"
        hist_html = "<div class='hist-box'><b>Registro de Movimentacoes (Dia/Hora):</b><br>" + "<br>".join(hist) + "</div>"
        h += f"<div class='card'><div style='display:flex;justify-content:space-between'><b>OS: {r['numero_os']} - {r['cliente']}</b><span class='bdg'>{r['status_etapa']}</span></div><p><b>Servico:</b> {r['tipo']} | <b>Processos:</b> {r.get('processos_os') or 'Geral'} | <b>Prazo:</b> {r['data']} {r['hora']}<br><b>Op:</b> {r.get('operador_resp') or '-'} | <b>Mont:</b> {r.get('montador_resp') or '-'}</p>{chk_html}<div>{links}</div>{ent_box}{prot_box}{ped_box}{lf}<div style='margin-top:6px'>{ac}</div>{hist_html}</div>"
    h += "</div>"
    h += "<div id='sec_conc' style='display:none'><div class='card'><h3>Servicos Concluidos (Catalogados por Mes)</h3>"
    por_mes = {}
    for c in concluidas:
        chave = c['data'][3:] if len(c.get('data','')) >= 10 else 'Outros'
        por_mes.setdefault(chave, []).append(c)
    for mes, lista in sorted(por_mes.items(), reverse=True):
        h += f"<h4>Mes/Ano: {mes} ({len(lista)} OS)</h4>"
        for c in lista:
            adm = f" <a href='/reabrir_os/{c['id']}' class='btn bo'>Reabrir OS (Master)</a>" if perfil == 'MASTER' else ""
            h += f"<div style='border:1px solid #ddd;padding:8px;border-radius:5px;margin-bottom:6px'><b>OS {c['numero_os']} - {c['cliente']}</b> ({c['tipo']}) - Finalizada <a href='/pasta/{c['id']}' class='btn bb'>Abrir Pasta Arquivos</a>{adm}</div>"
    h += "</div></div>"
    sem_atual = datetime.now().strftime("%Y-S%W")
    pts_rows = supabase.table("pontuacoes").select("*").eq("semana_ref", sem_atual).execute().data
    ranking = {}
    for pt in pts_rows:
        u_pt = pt['usuario']
        ranking.setdefault(u_pt, {'perfil': pt['perfil'], 'total': 0, 'qtd': 0, 'prazo': 0})
        ranking[u_pt]['total'] += pt['pontos']
        ranking[u_pt]['qtd'] += 1
        if pt['no_prazo']:
            ranking[u_pt]['prazo'] += 1
    h += f"<div id='sec_rank' style='display:none'><div class='card'><h3>Pontuacao & Media Semanal ({sem_atual}) - Bonificacao por Prazos</h3><table border='1' cellpadding='8' style='width:100%;border-collapse:collapse'><tr><th>Colaborador</th><th>Funcao</th><th>Demandas</th><th>No Prazo</th><th>Total Pts</th><th>Media Semanal</th></tr>"
    for nome_u, st_u in sorted(ranking.items(), key=lambda x: x[1]['total'], reverse=True):
        med = round(st_u['total'] / st_u['qtd'], 1) if st_u['qtd'] else 0
        h += f"<tr><td><b>{nome_u}</b></td><td>{st_u['perfil']}</td><td>{st_u['qtd']}</td><td>{st_u['prazo']}/{st_u['qtd']}</td><td>{st_u['total']}</td><td><b>{med} pts</b></td></tr>"
    h += "</table></div></div>"
    h += """<script>
const CLIENT_ID='254253549630-igig8kp8f75g9fpebajvt6un7mqd0dpj'+'.apps.googleusercontent'+'.com';
const G_SCOPE='https://www.googleapis'+'.com/auth/drive.file';
const G_FILES='https://www.googleapis'+'.com/drive/v3/files';
const G_UPLOAD='https://www.googleapis'+'.com/upload/drive/v3/files?uploadType=resumable';
const MESES_N={'01':'01-Janeiro','02':'02-Fevereiro','03':'03-Marco','04':'04-Abril','05':'05-Maio','06':'06-Junho','07':'07-Julho','08':'08-Agosto','09':'09-Setembro','10':'10-Outubro','11':'11-Novembro','12':'12-Dezembro'};
let gToken=sessionStorage.getItem('g_token')||'';
function marcarDl(oid, fn){fetch('/registrar_download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({oid:oid,fn:fn})});}
function gerarPngLeve(file){return new Promise((res)=>{if(!file.type.startsWith('image/'))return res(null);let img=new Image();img.onload=()=>{let max=1000,w=img.width,h=img.height;if(w>max||h>max){if(w>h){h=Math.round(h*max/w);w=max;}else{w=Math.round(w*max/h);h=max;}}let c=document.createElement('canvas');c.width=w;c.height=h;c.getContext('2d').drawImage(img,0,0,w,h);c.toBlob((b)=>res(b?new File([b],'preview.png',{type:'image/png'}):null),'image/png',0.8);};img.onerror=()=>res(null);img.src=URL.createObjectURL(file);});}
function carregarScriptGoogle(){return new Promise((res,rej)=>{if(typeof google!=='undefined')return res();let s=document.createElement('script');s.src='https://accounts.google'+'.com/gsi/client';s.onload=res;s.onerror=()=>rej(new Error('Erro Google'));document.head.appendChild(s);});}
async function pedirTokenGoogle(){if(gToken)return gToken;await carregarScriptGoogle();return new Promise((res,rej)=>{const client=google.accounts.oauth2.initTokenClient({client_id:CLIENT_ID,scope:G_SCOPE,callback:(resp)=>{if(resp.error)return rej(new Error(resp.error));gToken=resp.access_token;sessionStorage.setItem('g_token',gToken);res(gToken);}});client.requestAccessToken();});}
async function pegarOuCriarPasta(nome, parentId, token){let q=encodeURIComponent(`name='${nome.replace(/'/g,"")}' and mimeType='application/vnd.google-apps.folder' and trashed=false`+(parentId?` and '${parentId}' in parents`:` and 'root' in parents`));let r=await fetch(G_FILES+'?q='+q,{headers:{Authorization:'Bearer '+token}});let d=await r.json();if(d.files&&d.files.length>0)return d.files[0].id;let meta={name:nome,mimeType:'application/vnd.google-apps.folder'};if(parentId)meta.parents=[parentId];let c=await fetch(G_FILES,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(meta)});let cd=await c.json();return cd.id;}
async function subirBinarioDrive(file, caminhoPastas, nomeFinal, token){let parentId=await pegarOuCriarPasta('RPG_SISTEMA_ONLINE',null,token);for(let part of caminhoPastas.split('/')){if(part)parentId=await pegarOuCriarPasta(part,parentId,token);}let init=await fetch(G_UPLOAD,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','X-Upload-Content-Type':file.type||'application/octet-stream','X-Upload-Content-Length':file.size},body:JSON.stringify({name:nomeFinal,parents:[parentId]})});let uploadUrl=init.headers.get('Location');let up=await fetch(uploadUrl,{method:'PUT',body:file});let fData=await up.json();await fetch(G_FILES+'/'+fData.id+'/permissions',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify({role:'reader',type:'anyone'})});return 'https://drive.'+'google.'+'com/uc?export=download&id='+fData.id;}
async function enviarOSDrive(e){e.preventDefault();let btn=document.getElementById('btn_salvar_os');btn.disabled=true;btn.innerText='Enviando ao Google Drive...';try{let token=await pedirTokenGoogle();let os_n=document.getElementById('f_os').value.trim(),cli=document.getElementById('f_cli').value.trim();let d_raw=document.getElementById('f_dat').value,p=d_raw.split('-'),dat=`${p[2]}/${p[1]}/${p[0]}`;let pasta=`${p[0]}/${MESES_N[p[1]]}/${p[2]}-${p[1]}-${p[0]}/OS_${os_n.replace(/[^a-zA-Z0-9]/g,'_')}_${cli.replace(/[^a-zA-Z0-9]/g,'_')}`;let procs=Array.from(document.querySelectorAll('input[name="proc"]:checked')).map(x=>x.value).join(', ');let url_os='',fo=document.getElementById('f_arq_os').files[0];if(fo){let u1=await subirBinarioDrive(fo,pasta,`OS_${os_n}_${fo.name}`,token);let p1=await gerarPngLeve(fo);let up1=p1?await subirBinarioDrive(p1,pasta,`Preview_OS_${os_n}.png`,token):'';url_os=up1?(u1+'|'+up1):u1;}let lays=[],fls=document.getElementById('f_lays').files;for(let i=0;i<fls.length;i++){btn.innerText=`Enviando Arquivo ${i+1}/${fls.length}...`;let u2=await subirBinarioDrive(fls[i],pasta,`Arquivo_${i+1}_${fls[i].name}`,token);let p2=await gerarPngLeve(fls[i]);let up2=p2?await subirBinarioDrive(p2,pasta,`Preview_Arquivo_${i+1}.png`,token):'';lays.push(up2?(u2+'|'+up2):u2);}await fetch('/novo_servico',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({numero_os:os_n,cliente:cli,tipo:document.getElementById('f_tip').value.trim(),data:dat,hora:document.getElementById('f_hor').value,observacoes:document.getElementById('f_obs').value,processos_os:procs,caminho_pdf:url_os,caminhos_layouts:lays,pasta_os:pasta})});location.reload();}catch(err){gToken='';sessionStorage.removeItem('g_token');alert('Erro: '+err.message);btn.disabled=false;btn.innerText='AGENDAR SERVICO NO GOOGLE DRIVE';}}
async function enviarProtocoloDrive(e, oid, pasta){e.preventDefault();let btn=document.getElementById('btn_prova_'+oid);btn.disabled=true;btn.innerText='Salvando fotos & protocolo...';try{let token=await pedirTokenGoogle();let fls=document.getElementById('f_prova_'+oid).files,urls=[];let base=(pasta||('OS_'+oid))+'/Fotos_Execucao';for(let i=0;i<fls.length;i++)urls.push(await subirBinarioDrive(fls[i],base,`Prova_${Date.now()}_${i}_${fls[i].name}`,token));await fetch('/concluir_montagem/'+oid,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fotos:urls,recebedor:document.getElementById('rec_nome_'+oid).value,tel:document.getElementById('rec_tel_'+oid).value,email:document.getElementById('rec_email_'+oid).value,itens:document.getElementById('rec_itens_'+oid).value})});location.reload();}catch(err){gToken='';sessionStorage.removeItem('g_token');alert('Erro: '+err.message);btn.disabled=false;btn.innerText='Salvar Fotos no Drive & Gerar Protocolo';}}
function abrirAba(n){['os','novo','users','conc','rank'].forEach(a=>{let s=document.getElementById('sec_'+a),b=document.getElementById('tab_'+a);if(s)s.style.display=(a===n)?'block':'none';if(b)b.className=(a===n)?'btn bb':'btn bz'})}
let ctx=null;function ativarSom(){ctx=new(window.AudioContext||window.webkitAudioContext)();bipe();alert('Som ativado!')}
function bipe(){if(!ctx)return;let o=ctx.createOscillator();o.frequency.setValueAtTime(880,ctx.currentTime);o.connect(ctx.destination);o.start();o.stop(ctx.currentTime+.4)}
let ult=0;function chk(){fetch('/api/alertas').then(r=>r.json()).then(d=>{let b=document.getElementById('pa');if(!d.length){b.innerHTML='';return}let s='',u=false;d.forEach(a=>{if(a.atrasado)u=true;s+=`<div class='${a.atrasado?'al at':'al'}'><b>${a.atrasado?'ALERTA - '+a.min+'m':'Faltam '+a.hrs+'h'} - OS ${a.os} (${a.cliente})</b><br>${a.status}</div>`});b.innerHTML=s;if(Date.now()-ult>(u?1800000:7200000)){bipe();ult=Date.now()}})}setInterval(chk,15000);chk();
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

@app.route('/reabrir_os/<int:oid>')
def reabrir_os(oid):
    if session.get('perfil') == 'MASTER':
        reg_mov(oid, f"OS reaberta por {session['user']}", "REABERTA PELO MASTER", {"concluido": 0})
    return redirect('/')

@app.route('/encaminhar_sup/<int:oid>', methods=['POST'])
def encaminhar_sup(oid):
    sup = request.form['supervisor']
    reg_mov(oid, f"Encaminhada por {session['user']} (Master) para Supervisor {sup}", f"ENCAMINHADA P/ SUPERVISOR ({sup})")
    return redirect('/')

@app.route('/receber_sup/<int:oid>')
def receber_sup(oid):
    reg_mov(oid, f"Recebida pelo Supervisor {session['user']}", f"RECEBIDA PELO SUPERVISOR ({session['user']})")
    return redirect('/')

@app.route('/pedir_material/<int:oid>', methods=['POST'])
def pedir_material(oid):
    rows = supabase.table("agendamentos").select("pedidos_operador").eq("id", oid).execute().data
    peds = json.loads(rows[0]['pedidos_operador']) if (rows and rows[0].get('pedidos_operador')) else []
    peds.append({"operador": session['user'], "itens": request.form['itens'].strip(), "data": agora_str(), "status": "PENDENTE"})
    supabase.table("agendamentos").update({"pedidos_operador": json.dumps(peds)}).eq("id", oid).execute()
    reg_mov(oid, f"Pedido de material solicitado por {session['user']}: {request.form['itens'].strip()}")
    return redirect('/')

@app.route('/gerar_requisicao/<int:oid>', methods=['POST'])
def gerar_requisicao(oid):
    rows = supabase.table("agendamentos").select("requisicoes_material, pedidos_operador").eq("id", oid).execute().data
    reqs = json.loads(rows[0]['requisicoes_material']) if (rows and rows[0].get('requisicoes_material')) else []
    peds = json.loads(rows[0]['pedidos_operador']) if (rows and rows[0].get('pedidos_operador')) else []
    for p in peds:
        p['status'] = 'ATENDIDO'
    reqs.append({"autor": session['user'], "itens": request.form['itens'].strip(), "data": agora_str()})
    supabase.table("agendamentos").update({"requisicoes_material": json.dumps(reqs), "pedidos_operador": json.dumps(peds)}).eq("id", oid).execute()
    reg_mov(oid, f"Requisicao de Material #{len(reqs)} gerada por {session['user']}")
    return redirect('/')
@app.route('/atribuir_op/<int:oid>', methods=['POST'])
def atribuir_op(oid):
    op = request.form['operador']
    reg_mov(oid, f"Encaminhada por {session['user']} para Operador {op}", f"EM PRODUCAO ({op})", {"operador_resp": op})
    return redirect('/')

@app.route('/etapa_op_ok/<int:oid>')
def etapa_op_ok(oid):
    r = supabase.table("agendamentos").select("*").eq("id", oid).execute().data[0]
    pts, np = registrar_pontos(session['user'], 'OPERADOR', r['numero_os'], 'Producao', r['data'], r['hora'])
    session['elogio'] = f"Excelente trabalho, {session['user']}! Etapa concluida {'ANTES DO PRAZO' if np else 'com sucesso'} (+{pts} pontos na sua media semanal)."
    reg_mov(oid, f"Producao concluida por {session['user']} e devolvida ao Supervisor (+{pts} pts)", "PRODUCAO CONCLUIDA (Retorno Supervisor)")
    return redirect('/')

@app.route('/receber_retorno_op/<int:oid>')
def receber_retorno_op(oid):
    reg_mov(oid, f"Retorno da producao conferido por Supervisor {session['user']}", "CONFERIDO PELO SUPERVISOR")
    return redirect('/')

@app.route('/atribuir_mt/<int:oid>', methods=['POST'])
def atribuir_mt(oid):
    mt = request.form['montador']
    ent = {"endereco": request.form['endereco'].strip(), "maps": request.form.get('maps','').strip(), "contato": request.form['contato'].strip()}
    reg_mov(oid, f"Liberada p/ Entrega/Montagem ({mt}) por {session['user']} - Local: {ent['endereco']}", f"PRONTO P/ ENTREGA ({mt})", {"montador_resp": mt, "dados_entrega": json.dumps(ent)})
    return redirect('/')

@app.route('/concluir_montagem/<int:oid>', methods=['POST'])
def concluir_montagem(oid):
    d = request.json
    r = supabase.table("agendamentos").select("*").eq("id", oid).execute().data[0]
    fa = json.loads(r['fotos_execucao']) if r.get('fotos_execucao') else []
    fa.extend(d.get('fotos', []))
    prot = {"recebedor": d.get('recebedor',''), "tel": d.get('tel',''), "email": d.get('email',''), "itens": d.get('itens',''), "horario": agora_str()}
    pts, np = registrar_pontos(session['user'], 'MONTADOR', r['numero_os'], 'Entrega/Montagem', r['data'], r['hora'])
    session['elogio'] = f"Otimo servico de campo, {session['user']}! Entrega concluida {'NO PRAZO' if np else ''} (+{pts} pts na media semanal)."
    reg_mov(oid, f"Protocolo de entrega gerado por {session['user']} (Recebido por {prot['recebedor']}) (+{pts} pts)", "MONTAGEM CONCLUIDA (Aguardando Baixa Master)", {"fotos_execucao": json.dumps(fa), "protocolo_entrega": json.dumps(prot)})
    return jsonify({"ok": True})

@app.route('/baixa_master/<int:oid>')
def baixa_master(oid):
    if session.get('perfil') == 'MASTER':
        r = supabase.table("agendamentos").select("*").eq("id", oid).execute().data[0]
        if r.get('operador_resp'):
            registrar_pontos(r['operador_resp'], 'OPERADOR', r['numero_os'], 'Baixa Final', r['data'], r['hora'])
        reg_mov(oid, f"BAIXA DEFINITIVA efetuada por {session['user']} (Master)", "FINALIZADO", {"concluido": 1})
    return redirect('/')

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 5000)))
