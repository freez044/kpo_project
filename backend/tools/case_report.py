"""Локальный читаемый отчёт pytest: тест-кейс, UML, техника, исходник, результат."""
from pathlib import Path
import argparse,csv,html,json

def build(results,output):
    data=json.loads(Path(results).read_text(encoding='utf-8'))
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    rows=data['results']
    keys=['case_id','title','uml','technique','outcome','nodeid','duration','detail']
    with (output/'test-results.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=keys,extrasaction='ignore',delimiter=';');writer.writeheader()
        for row in rows:writer.writerow({**row,'uml':', '.join(row['uml'])})
    cells=[]
    for row in rows:
        fields=[row.get('case_id'),row.get('title'),', '.join(row['uml']),row.get('technique'),row['outcome'],row['nodeid'],f"{row['duration']:.3f}"]
        cells.append('<tr>'+''.join('<td>'+html.escape(str(value or ''))+'</td>' for value in fields)+'</tr>')
    page='''<!doctype html><html lang="ru"><meta charset="utf-8"><title>Протокол тестов ЛР 5</title><style>body{font:15px/1.5 Arial;margin:28px;color:#213245}table{border-collapse:collapse;width:100%}td,th{padding:9px;border:1px solid #ccd5df;text-align:left;vertical-align:top}th{background:#e9eff5}tr:nth-child(even){background:#f7f9fb}td:last-child{white-space:nowrap}td{overflow-wrap:anywhere}input{padding:10px;width:100%;margin-bottom:16px;box-sizing:border-box}</style><h1>Протокол тестов ЛР 5</h1><p>PASS — успешно. XFAIL — воспроизведён известный дефект, это не успешная проверка.</p><input id="filter" placeholder="Найти кейс, сценарий UML или результат"><table><thead><tr><th>ID</th><th>Проверка</th><th>UML</th><th>Техника</th><th>Результат</th><th>Тест</th><th>Секунды</th></tr></thead><tbody>'''+''.join(cells)+'''</tbody></table><script>document.querySelector('#filter').addEventListener('input',e=>{const q=e.target.value.toLowerCase();for(const r of document.querySelectorAll('tbody tr'))r.hidden=!r.textContent.toLowerCase().includes(q)});</script></html>'''
    (output/'test-results.html').write_text(page,encoding='utf-8')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--results',required=True);parser.add_argument('--output',required=True);args=parser.parse_args();build(args.results,args.output)
