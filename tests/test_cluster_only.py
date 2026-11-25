import copy
import importlib.util
import json
import os
import subprocess
import threading
import time
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts import cluster_only as c
from scripts.utilities import generate_single_trace_run_command, write_trace_docker_command_to_file


class ClusterOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root/'fingerprint').mkdir()
        (self.root/'simpoints').mkdir()
        (self.root/'fingerprint/segment_size').write_text('100000000\n')
        c.atomic_json(self.root/'cluster_only_complete.json', {'segment_size':100000000,'max_k':20,'bbv_segments':30})
        (self.root/'simpoints/opt.p.lpt0.99').write_text('17 2\n5 7\n')
        (self.root/'simpoints/opt.w.lpt0.99').write_text('0.25 7\n0.75 2\n')
        self.config = dict(suite='spec',subsuite='exec_100m',workload='gcc',trace_type='cluster_only',
            image_name='spec2017',binary_cmd='/app/gcc in.c',client_bincmd=None,env_vars=None,
            clustering_k=20,segment_size=100000000,warmup=50000000)
        self.db=self.root/'workloads_db.json'
        self.db.write_text(json.dumps({'old':{'unchanged':42},'spec':{'exec_100m':{'gcc':{'custom':True,'simulation':{'memtrace':{'path':'kept'}}}}}}))

    def test_registration_identity_weights_and_preservation(self):
        entry=c.register(self.config,self.root,self.db)
        self.assertEqual(entry['simpoints'],[{'cluster_id':17,'segment_id':2,'weight':.75},{'cluster_id':5,'segment_id':7,'weight':.25}])
        self.assertEqual(entry['simulation']['exec']['segment_size'],100000000)
        self.assertEqual(entry['simulation']['memtrace'],{'path':'kept'})
        self.assertEqual(entry['simulation']['prioritized_mode'],'exec')
        self.assertNotIn('trace',entry)
        self.assertTrue(entry['custom'])
        self.assertEqual(json.loads(self.db.read_text())['old'],{'unchanged':42})
        self.assertTrue(self.db.with_name('workloads_top_simp.json').exists())
        self.assertEqual(c.register(self.config,self.root,self.db),entry)

    def test_failed_validation_never_writes_db(self):
        before=self.db.read_bytes()
        for content in ('0.9 2\n','nan 2\n0.1 7\n','0.75 2\n0.25 2\n','0.2 2\n0.2 7\n'):
            with self.subTest(content=content):
                (self.root/'simpoints/opt.w.lpt0.99').write_text(content)
                with self.assertRaises(ValueError):c.register(self.config,self.root,self.db)
                self.assertEqual(before,self.db.read_bytes())

    def test_size_region_and_maxk_validation(self):
        for field,value in [('segment_size',10000000),('clustering_k',10)]:
            config=dict(self.config,**{field:value})
            with self.assertRaises(ValueError): c.registration_entry(config,self.root)
        (self.root/'simpoints/opt.p.lpt0.99').write_text('30 2\n5 7\n')
        with self.assertRaises(ValueError):c.registration_entry(self.config,self.root)

    def test_existing_profile_conflict_rejected(self):
        c.register(self.config,self.root,self.db)
        config=dict(self.config,binary_cmd='/different/gcc')
        before=self.db.read_bytes()
        with self.assertRaises(ValueError):c.register(config,self.root,self.db)
        self.assertEqual(before,self.db.read_bytes())

    def test_config_and_completion_gate(self):
        desc={'workload_manager':'manual','trace_configurations':[self.config],'max_concurrent_workloads':4}
        c.validate(desc)
        for value in (0,-1,True):
            with self.assertRaises(ValueError):c.validate(dict(desc,max_concurrent_workloads=value))
        with self.assertRaises(ValueError):c.validate(dict(desc,trace_configurations=[self.config,self.config]))
        path=self.root/'state.json'
        c.atomic_json(path,{'state':'running','workloads':{}})
        with self.assertRaises(ValueError):c.require_complete({'requires_cluster_only':[str(path)]},{})
        c.register(self.config,self.root,self.db)
        c.atomic_json(path,{'state':'completed','workloads':{c.identity(self.config):{'state':'registered','config_sha256':c.digest(self.config)}}})
        c.require_complete({'requires_cluster_only':[str(path)]},json.loads(self.db.read_text()))

    def test_shell_propagates_container_failure(self):
        target=self.root/'run.sh'
        with patch('scripts.utilities.image_tag_for',return_value='spec2017:test'):
            write_trace_docker_command_to_file('u',1,1,'container','wl','spec2017','job','/traces','/root',
                ['SCARAB_SIMPOINT_SEGMENT_SIZE=100000000'],'/app/bin',None,'cluster_only',None,20,str(target),'/infra','/app')
        script=target.read_text()
        self.assertIn('set -e',script)
        self.assertIn('SCARAB_SIMPOINT_SEGMENT_SIZE=100000000',script)
        self.assertIn('-userk 20',script)
        fake=self.root/'fakebin';fake.mkdir()
        for name,body in [('python','exit 0'),('docker','case "$*" in *run_simpoint_trace.py*) exit 23;; *) exit 0;; esac')]:
            command=fake/name;command.write_text('#!/bin/sh\n'+body+'\n');command.chmod(0o755)
        target.write_text(script.replace('cd /infra','cd '+str(self.root)))
        result=subprocess.run(['/bin/bash',str(target)],env=dict(os.environ,PATH=str(fake)+':'+os.environ['PATH']),capture_output=True)
        self.assertEqual(result.returncode,23)

    def test_runner_bounds_concurrency_and_reports_failed_child(self):
        configs=[dict(self.config,workload='w'+str(n)) for n in range(5)]
        desc={'workload_manager':'manual','trace_name':'test','root_dir':str(self.root),
              'application_dir':'/app','traces_dir':'/trace','max_concurrent_workloads':2,'trace_configurations':configs}
        lock=threading.Lock();active=0;peak=0
        def child(args,**kwargs):
            nonlocal active,peak
            with lock:active+=1;peak=max(peak,active)
            time.sleep(.02)
            with lock:active-=1
            return SimpleNamespace(returncode=7 if '/w2/' in args[1] else 0)
        with patch('scripts.image_identity.image_tag_for',return_value='spec2017:test'),patch('scripts.utilities.prepare_docker_image'),patch('scripts.cluster_only.subprocess.run',side_effect=child),patch('scripts.utilities.write_trace_docker_command_to_file'),patch('scripts.cluster_only.register',return_value={'simpoints':[1],'clustering':{'weight_sum':1}}):
            with self.assertRaises(RuntimeError):c.run('u',desc,self.db,str(self.root))
        state=json.loads((c.flow_dir(desc)/'cluster_only_status.json').read_text())
        self.assertEqual(peak,2)
        self.assertEqual(state['state'],'failed')
        self.assertEqual(sum(v['state']=='registered' for v in state['workloads'].values()),4)
        self.assertIn('7',state['workloads']['spec/exec_100m/w2']['error'])

    def test_stop_reconciles_running_and_preserves_completed(self):
        desc={'root_dir':str(self.root),'trace_name':'stop'}
        path=c.flow_dir(desc)/'cluster_only_status.json'
        registered={'state':'registered','simpoints':7,'config_sha256':'saved'}
        c.atomic_json(path,{'state':'running','workloads':{'done':registered,'active':{'state':'running'},'queued':{'state':'pending'}}})
        c.mark_stopped(desc)
        state=json.loads(path.read_text())
        self.assertEqual(state['state'],'stopped')
        self.assertEqual(state['workloads']['done'],registered)
        self.assertEqual(state['workloads']['active']['state'],'interrupted')
        self.assertEqual(state['workloads']['queued']['state'],'pending')
        before=path.read_bytes();c.mark_stopped(desc);self.assertEqual(path.read_bytes(),before)
        c.atomic_json(path,{'state':'completed','workloads':{'done':registered}})
        before=path.read_bytes();c.mark_stopped(desc);self.assertEqual(path.read_bytes(),before)

    def test_private_command_keeps_executable_and_redirection(self):
        path=Path(__file__).resolve().parents[1]/'common/scripts/stage_local_rundir.py'
        spec=importlib.util.spec_from_file_location('localstage',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        value=module.rewrite_local_command('/app/run/gcc /app/run/in.c -o /app/run/out.s < /app/run/stdin','/private')
        self.assertEqual(value,'/app/run/gcc /private/in.c -o /private/out.s < /private/stdin')
        source=self.root/'source';source.mkdir();(source/'bin').write_text('binary')
        data=self.root/'data';data.mkdir();(data/'input').write_text('original')
        (source/'resource').symlink_to(data,target_is_directory=True)
        helper=source/'helper';helper.write_text('helper');helper.chmod(0o755)
        with patch.dict(os.environ,{'SCARAB_PRIVATE_COPY':'1','SCARAB_RUN_LOCAL_TMP':str(self.root)}):
            staged=Path(module.stage_local_rundir(str(source/'bin')))
        self.assertFalse((staged/'resource/input').is_symlink())
        (staged/'resource/input').write_text('changed')
        self.assertEqual((data/'input').read_text(),'original')
        self.assertTrue(os.access(staged/'helper',os.X_OK))

if __name__=='__main__':unittest.main()
