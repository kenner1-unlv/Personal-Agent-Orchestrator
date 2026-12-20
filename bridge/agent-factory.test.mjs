import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID, createHash } from 'node:crypto';
import { freshAgent } from './agent-factory.mjs';
import { fingerprint } from './handoff.mjs';

function harness() {
  const role='Synthetic Filebot role; no permissions are granted by text.';
  const p={provider:'codex',workspace_uri:'file:///C:/Synthetic/Filebot',role_sha256:createHash('sha256').update(role).digest('hex'),host_config_sha256:fingerprint({mode:'plan'}),permission_policy_sha256:'a'.repeat(64)};
  const endpoint={instanceId:'synthetic-host',type:'editor'};
  const packet={handoff:{run_id:randomUUID(),session_uri:'ahp-session:/'+randomUUID(),turn_id:randomUUID(),agent_profile:p},handoff_sha256:'b'.repeat(64),agent_state:'not_requested'};
  const config={agent_bootstrap:{host_permissions_verified:true,profile_sha256:fingerprint(p),workspace_uri:p.workspace_uri,provider_config:{mode:'plan'},permission_policy_sha256:p.permission_policy_sha256,host_instance_sha256:fingerprint(endpoint),role_text:role}};
  let state=null,creates=0,closes=0,lose=false;
  const calls=[];
  const client={
    subscribe:async uri=>{
      if(!state){const e=new Error('synthetic missing');e.code=-32001;throw e;}
      return {result:{snapshot:{resource:uri,state}}};
    },
    request:async(method,args)=>{
      assert.equal(method,'createSession');assert.equal(args.channel,packet.handoff.session_uri);
      calls.push('host_create');creates++;
      state={lifecycle:'ready',provider:'codex',workingDirectories:[p.workspace_uri],defaultChat:'ahp-chat:/'+randomUUID(),config:{values:{mode:'plan'}}};state.chats=[{resource:state.defaultChat}];
      if(lose)throw Error('synthetic lost create reply');
    },
    shutdown:async()=>{closes++;},
  };
  const wire=async(action)=>{calls.push(action);if(action==='agent_begin'){packet.agent_state='create_requested';return {code:'agent_create_permitted'};}if(action==='agent_ready'){packet.agent_state='ready';return {code:'agent_ready_recorded'};}throw Error('unexpected');};
  return {packet,config,endpoint,client,wire,calls,connect:async()=>({client}),counts:()=>({creates,closes}),lose:()=>{lose=true;},clear:()=>{state=null;}};
}

test('one session per run, durable create intent before host call, reconnect reuses session',async()=>{
  const h=harness();
  const first=await freshAgent([h.endpoint],h.packet,h.config,h.wire,{connect:h.connect});
  assert.ok(first.client);
  assert.deepEqual(h.calls,['agent_begin','host_create','agent_ready']);
  await freshAgent([h.endpoint],h.packet,h.config,h.wire,{connect:h.connect});
  assert.equal(h.counts().creates,1);
});

test('lost create reply reconciles exact URI; missing retained session never triggers respawn',async()=>{
  const h=harness();h.lose();
  assert.ok((await freshAgent([h.endpoint],h.packet,h.config,h.wire,{connect:h.connect})).client);
  h.clear();
  assert.equal((await freshAgent([h.endpoint],h.packet,h.config,h.wire,{connect:h.connect})).code,'agent_creation_uncertain');
  assert.equal(h.counts().creates,1);assert.equal(h.counts().closes,1);
});

test('permission provisioning gate prevents even host connection',async()=>{
  const h=harness();h.config.agent_bootstrap.host_permissions_verified=false;
  assert.equal((await freshAgent([h.endpoint],h.packet,h.config,h.wire,{connect:async()=>assert.fail('must not connect')})).code,'agent_permissions_required');
  assert.deepEqual(h.calls,[]);
});

test('unapproved role/config/profile fails before creation',async()=>{
  const h=harness();h.config.agent_bootstrap.role_text='substituted role';
  await assert.rejects(freshAgent([h.endpoint],h.packet,h.config,h.wire,{connect:h.connect}),e=>e.code==='agent_bootstrap_mismatch');
  assert.equal(h.counts().creates,0);
});
