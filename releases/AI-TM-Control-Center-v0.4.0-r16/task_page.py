"""Escaped HTML for the central task ledger."""
import datetime as dt
import html
from uuid import uuid4

from task_queue import TARGETS


def render(queue, route, csrf, notice=""):
    def esc(value):
        return html.escape(str(value if value is not None else "—"), quote=True)

    def form(action, content):
        return f'''<form method="post" action="{esc(route)}/tasks/{action}">
<input type="hidden" name="csrf" value="{esc(csrf)}">{content}</form>'''

    rows, events = queue.view()
    options = "".join(f'<option value="{esc(key)}">{esc(label)}</option>'
                      for key, label in TARGETS.items())
    dependencies = "".join(f'<option value="{esc(row["id"])}">{esc(row["title"])} · {esc(row["id"][:8])}</option>'
                           for row in rows)
    create = form("create", f'''<input type="hidden" name="request_id" value="{uuid4().hex}"><label>Görev adı <input name="title" maxlength="100" required></label>
<label>Hedef <select name="target">{options}</select></label>
<label>Öncelik <input name="priority" type="number" min="1" max="5" value="3" required></label>
<label>Zaman aşımı (sn) <input name="timeout" type="number" min="5" max="120" value="30" required></label>
<label>Bağımlılık <select name="dependency"><option value="">Yok</option>{dependencies}</select></label>
<button>Görev oluştur</button>''')
    run = form("run", '<button>Onaylı sıradaki görevi yürüt</button>')
    labels = {"approve": "Onayla", "cancel": "İptal et", "retry": "Yeniden dene"}
    available = {"PENDING_APPROVAL": ("approve", "cancel"), "QUEUED": ("cancel",),
                 "RUNNING": ("cancel",), "FAILED": ("retry",), "TIMED_OUT": ("retry",)}
    cards = []
    for row in rows:
        actions = "".join(form(action, f'<input type="hidden" name="task" value="{esc(row["id"])}">'
                                       f'<button>{labels[action]}</button>')
                          for action in available.get(row["state"], ()))
        dependency = ""
        if row["dependency"]:
            dependency = f'<p>Bağımlılık {esc(row["dependency"][:8])} · {esc(row["dependency_state"])}</p>'
        cards.append(f'''<article><h3>{esc(row["title"])}</h3><p>{esc(row["id"][:8])} · {esc(row["state"])}
 · {esc(TARGETS[row["target"]])} · Öncelik {row["priority"]} · Deneme {row["attempt"]}</p>
{dependency}<p>Sonuç {esc(row["result"])}</p><div class="actions">{actions}</div></article>''')
    log = "".join(f'<li>{esc(dt.datetime.fromtimestamp(row["at"], dt.timezone.utc).isoformat(timespec="seconds"))}'
                  f' · {esc(row["task"][:8])} · {esc(row["state"])}</li>' for row in events)
    return f'''<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Merkezi Task Manager</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#121d24;color:#edf1ed;font:16px system-ui}}
main{{max-width:1500px;margin:auto;padding:clamp(16px,4vw,54px)}}a{{color:#b4e7cf}}
h1{{font-size:clamp(2rem,4vw,3.5rem)}}.layout{{display:grid;grid-template-columns:1fr 2fr;gap:16px}}
section,article{{padding:18px;background:#20313a;border:1px solid #40525a;border-radius:10px;min-width:0}}
article{{margin:10px 0}}label{{display:block;margin:8px 0}}
input,select,button{{font:inherit;padding:7px;max-width:100%}}p,li{{overflow-wrap:anywhere}}
label input,label select{{width:100%}}.actions{{display:flex;flex-wrap:wrap;gap:8px}}
@media(max-width:760px){{.layout{{grid-template-columns:1fr}}}}
</style><main><nav><a href="{esc(route)}">Yönetim</a> · <a href="{esc(route)}/resources">Kaynaklar</a>
 · <a href="{esc(route)}/tasks">Yenile</a></nav><h1>Merkezi Task Manager</h1>
<p>Yerel yürütme sabit bir test işlemiyle sınırlı. Bulut gönderimi simüle edilir. Otomatik dağıtım kapalı.</p>
<p role="status">{esc(notice)}</p><div class="layout">
<section><h2>Görev oluştur</h2>{create}</section>
<section><h2>Görev kuyruğu</h2>{run}{"".join(cards) or "<p>Görev kaydı yok.</p>"}</section></div>
<section><h2>Yürütme geçmişi</h2><ol>{log}</ol></section></main></html>'''
