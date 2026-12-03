"""Opt-in live model contract evaluation against isolated synthetic HTTP workflows.

Run from the repo root with python -B -m scripts.evaluate_models --live --model ID
--output PATH. Uses the user's configured model transport but synthetic market
evidence and an ephemeral research store. Never connects a broker or submits a
real order. Results measure workflow correctness, not predictive accuracy.
"""
import argparse
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from unittest.mock import patch

from nifty100_weekly.nifty100_adapter.ai_strategy import installed_models
from nifty100_weekly.nifty100_adapter.deployment import Runtime
from nifty100_weekly.nifty100_adapter.strategy_builder import validate_weights
from nifty100_weekly.nifty100_adapter.web_app import create_server
from tests.research_fixture import complete_research


def evaluate(model, output, *, probe=None, workflow='all'):
    frame,evidence,records=complete_research()
    report={'model':model,'startedAt':datetime.now(timezone.utc).isoformat(),
        'scope':'Live model transport; synthetic dated market evidence; isolated HTTP server',
        'predictiveAccuracy':'Not measured: requires a frozen point-in-time holdout dataset',
        'liveOrders':False,'workflow':workflow,'stages':[]}
    selected={'all':None,'basket':{'weekly_paper_basket'},'weekly':{'weekly_paper_basket','weekly_optional_three_agent_review'},
        'monthly':{'monthly_maker_checker','monthly_optional_three_agent_review'},
        'committee':{'maker_checker_umpire'},'full48':{'full_48_ranking'}}[workflow]
    def save():
        output.parent.mkdir(parents=True,exist_ok=True)
        temporary=output.with_suffix('.tmp')
        temporary.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
        temporary.replace(output)
    def stage(name,run,check):
        if name!='connection' and selected is not None and name not in selected:
            return None
        if report.get('blocked'):
            report['stages'].append({'name':name,'status':'blocked','error':report['blocked']})
            save();return None
        started=monotonic()
        try:
            data=run()
            if isinstance(data,dict) and '_http_error' in data:
                if data['_http_error']>=500:
                    report['blocked']='Upstream model failed; remaining stages are blocked to avoid repeating unavailable inference.'
                raise ValueError(f"HTTP {data['_http_error']}: {data.get('error','Request failed')}")
            check(data)
            row={'name':name,'status':'passed','elapsedSeconds':round(monotonic()-started,2),'result':data}
        except Exception as error:
            row={'name':name,'status':'failed','elapsedSeconds':round(monotonic()-started,2),
                'errorType':type(error).__name__,'error':str(error)}
            data=None
        report['stages'].append(row);save()
        print(json.dumps({'model':model,**{k:v for k,v in row.items() if k!='result'}}),flush=True)
        return data
    def require(condition,message):
        if not condition: raise AssertionError(message)
    with ExitStack() as stack:
        folder=stack.enter_context(TemporaryDirectory(prefix='si-model-eval-'))
        stack.enter_context(patch.dict(os.environ,{'SI_TRADER_RESEARCH_STORE':folder,
            'INVESTRIGHT_API_KEY':'','INVESTRIGHT_ACCESS_TOKEN':''}))
        for target,value in (
            ('web_app.installed_models',[model]),('web_app.load_nifty100',(frame,evidence['market'])),
            ('data.nse_market.load_nifty100',(frame,evidence['market'])),
            ('full_catalogue.load_nifty100',(frame,evidence['market'])),
            ('research_committee.load_nifty100',(frame,evidence['market'])),
            ('web_app.readiness',(evidence,records)),('full_catalogue.readiness',(evidence,records)),
            ('research_committee.readiness',(evidence,records))):
            stack.enter_context(patch('nifty100_weekly.nifty100_adapter.'+target,side_effect=lambda *a,_v=value,**k:deepcopy(_v)))
        with redirect_stdout(sys.stderr): server=create_server(port=0,runtime=Runtime())
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        stack.callback(thread.join);stack.callback(server.server_close);stack.callback(server.shutdown)
        def request(path,body):
            client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=2500)
            try:
                client.request('POST',path,json.dumps(body),{'Origin':f'http://127.0.0.1:{server.server_port}',
                    'Content-Type':'application/json'})
                response=client.getresponse();result=json.loads(response.read())
                return result if response.status==200 else {'_http_error':response.status,**result}
            finally: client.close()
        if probe:
            report['connectionProbe']=json.loads(probe.read_text(encoding='utf-8'))
            connected=report['connectionProbe'].get('status')==200
            require(report['connectionProbe'].get('model')==model,'Probe belongs to another model')
        else:
            connected=stage('connection',lambda:request('/api/model-test',{'model':model}),
                lambda data:require(data.get('model')==model,'Model connection was not confirmed')) is not None
        if not connected:
            report['blocked']='Model connection failed; downstream model workflows were not invoked.'
            report['finishedAt']=datetime.now(timezone.utc).isoformat()
            save();return report
        body={'model':model,'objective':'Use only synthetic test evidence. Research only; no promised ROI.',
            'maxPositions':3,'execution':{'funding':'paper','paperCapital':125000,'cashBuffer':10,
                'scenarioMove':5,'paperAuto':True}}
        stage('full_48_ranking',lambda:request('/api/full-catalogue',body),lambda data:(
            require(data.get('parametersUsed')==48,'Not all 48 parameters were evaluated'),
            require(abs(sum(data.get('weights',{}).values())-100)<1e-6,'Score weights do not total 100'),
            require(data.get('tradeEligible') is False,'Research ranking enabled trading')))
        weekly=stage('weekly_paper_basket',lambda:request('/api/strategy',body),lambda data:(
            require(data['parameterRunReport']['total']==48,'Weekly omitted parameters'),
            require(data['execution']['budget']==125000,'Incorrect paper budget'),
            require(data['execution']['cashRemaining']>=12500,'Cash buffer violated')))
        monthly=stage('monthly_maker_checker',lambda:request('/api/strategy-builder',body),lambda data:(
            validate_weights(data['weights']),require(data['parameterRunReport']['total']==48,'Monthly omitted parameters'),
            require(data['status']=='research_only','Monthly proposal changed execution permissions')))
        committee=stage('maker_checker_umpire',lambda:request('/api/research-committee',{**body,'holdings':['TEST000']}),
            lambda data:(require(data.get('agentRunStatus')=='completed','Three agents did not finish'),
                require(data['evidenceAudit']['parametersEvaluated']==48,'Committee omitted parameters'),
                require(len(data['evidenceAudit']['agents'])==3,'Agent audit missing a role'),
                require(all(agent['references'] for agent in data['evidenceAudit']['agents']),'Agent supplied no citations'),
                require(data['tradeEligible'] is False,'Committee enabled trading')))
        for name,result in (('weekly',weekly),('monthly',monthly)):
            if selected is not None and name+'_optional_three_agent_review' not in selected:
                continue
            if result is None:
                report['stages'].append({'name':name+'_optional_three_agent_review','status':'blocked',
                    'error':'Source strategy did not complete; no reviewable server-owned result.'});continue
            stage(name+'_optional_three_agent_review',lambda r=result:request('/api/strategy-review',
                {'model':model,'runId':r['strategyReviewRuns'][0]['id']}),lambda data:(
                    require(data['readOnly'] is True,'Optional review was not read only'),
                    require(data['tradeEligible'] is False,'Optional review enabled trading')))
    report['finishedAt']=datetime.now(timezone.utc).isoformat();save();return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Explicitly authorize configured provider requests')
    parser.add_argument('--model',required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--probe',type=Path,help='Reuse a model-matched connection probe from this audit')
    parser.add_argument('--workflow',choices=('all','basket','weekly','monthly','committee','full48'),default='all')
    args=parser.parse_args()
    if not args.live: parser.error('Live provider requests require --live')
    if args.model not in installed_models(): parser.error('Model is not currently configured')
    result=evaluate(args.model,args.output,probe=args.probe,workflow=args.workflow)
    sys.exit(1 if result.get('blocked') or any(s['status']!='passed' for s in result['stages']) else 0)
