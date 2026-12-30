#!/usr/bin/env python3
"""Validate shipped auto-prompt graph wiring; optional live /object_info schema.

Run: python3 tools/test_auto_prompt.py [--schema /path/OpenRouterSimple.json]
No GPU generation or provider requests are made.
"""
import argparse
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = None
WIDGETS = ['model', 'reasoning_effort', 'timeout_seconds', 'temperature',
           'max_tokens', 'response_format', 'zdr', 'regenerate',
           'system_prompt', 'user_prompt', 'api_key']


def check_links(test, graph):
    nodes = {n['id']: n for n in graph['nodes']}
    links = {}
    for raw in graph.get('links', []):
        link = ([raw[k] for k in ('id', 'origin_id', 'origin_slot', 'target_id', 'target_slot', 'type')]
                if isinstance(raw, dict) else raw)
        ident, source, out_slot, target, in_slot, kind = link
        test.assertNotIn(ident, links)
        links[ident] = link
        if source == -10:
            test.assertIn(ident, graph['inputs'][out_slot]['linkIds'])
        else:
            test.assertIn(source, nodes)
            test.assertIn(ident, nodes[source]['outputs'][out_slot].get('links') or [])
        if target == -20:
            test.assertIn(ident, graph['outputs'][in_slot]['linkIds'])
        else:
            test.assertIn(target, nodes)
            test.assertEqual(nodes[target]['inputs'][in_slot]['link'], ident)
    for node in nodes.values():
        for index, socket in enumerate(node.get('inputs', [])):
            if socket.get('link') is not None:
                test.assertEqual(links[socket['link']][3:5], [node['id'], index])
        for index, socket in enumerate(node.get('outputs', [])):
            for ident in socket.get('links') or []:
                test.assertEqual(links[ident][1:3], [node['id'], index])


class AutoPromptContract(unittest.TestCase):
    def test_all_standalone_variants(self):
        paths = [p for p in (ROOT / 'workflows').rglob('*Auto Prompt*.json')
                 if 'I2V' in p.name or 'T2V' in p.name]
        self.assertEqual(len(paths), 4)
        for path in paths:
            with self.subTest(workflow=path.name):
                doc = json.loads(path.read_text())
                graphs = [doc, *doc.get('definitions', {}).get('subgraphs', [])]
                simple = [(g, n) for g in graphs for n in g['nodes'] if n['type'] == 'OpenRouterSimple']
                self.assertEqual(len(simple), 1)
                self.assertFalse(any(n['type'] == 'OpenRouterNode' for g in graphs for n in g['nodes']))
                graph, node = simple[0]
                for g in graphs:
                    check_links(self, g)
                vals = node['widgets_values_named']
                self.assertEqual(list(vals), WIDGETS)
                self.assertEqual(node['widgets_values'], list(vals.values()))
                self.assertEqual(vals['response_format'], 'text')
                self.assertTrue(vals['regenerate'])
                self.assertTrue(vals['system_prompt'])
                sockets = {s['name']: s for s in node['inputs']}
                expected_sockets = (['image', 'image_2', 'video', 'audio', 'user_prompt']
                                    if 'I2V' in path.name else ['image', 'video', 'audio', 'user_prompt'])
                self.assertEqual(list(sockets), expected_sockets + ['api_key'])
                self.assertIsNotNone(sockets['user_prompt']['link'])
                self.assertEqual(sockets['image']['link'] is not None, 'I2V' in path.name)
                self.assertEqual(vals['api_key'], '')
                internal = next(l for l in graph['links'] if l['id'] == sockets['api_key']['link'])
                self.assertEqual(internal['origin_id'], -10)
                self.assertEqual(graph['inputs'][internal['origin_slot']]['name'], 'api_key')
                self.assertEqual([o['name'] for o in node['outputs']], ['text', 'info', 'credits'])
                self.assertTrue(node['outputs'][0]['links'])
                for inst in doc['nodes']:
                    if inst['type'] == graph['id']:
                        self.assertEqual([s['name'] for s in inst['inputs']], [s['name'] for s in graph['inputs']])
                        self.assertEqual(inst['widgets_values_named']['api_key'], '')
                        key_input = next(s for s in inst['inputs'] if s['name'] == 'api_key')
                        link = next(l for l in doc['links'] if l[0] == key_input['link'])
                        source = next(n for n in doc['nodes'] if n['id'] == link[1])
                        self.assertEqual(source['type'], 'PrimitiveString')
                        self.assertIn('OpenRouter API Key', source['title'])
                        self.assertEqual(source['widgets_values'], [''])
                        self.assertEqual(source['widgets_values_named']['value'], '')
                if SCHEMA:
                    required = SCHEMA['input']['required']
                    optional = SCHEMA['input']['optional']
                    self.assertEqual(WIDGETS[:-1], SCHEMA['input_order']['required'])
                    self.assertEqual([o['type'] for o in node['outputs']], SCHEMA['output'])
                    for key, val in vals.items():
                        spec = {**required, **optional}[key]
                        if isinstance(spec[0], list):
                            self.assertIn(val, spec[0], key)
                        elif spec[0] in ('INT', 'FLOAT'):
                            self.assertGreaterEqual(val, spec[1]['min'])
                            self.assertLessEqual(val, spec[1]['max'])
                    for name, socket in sockets.items():
                        self.assertIn(name, {**required, **optional})
                        self.assertEqual(socket['type'], {**required, **optional}[name][0])

    def test_r2v_key_boxes_remain_connected(self):
        paths = list((ROOT / 'workflows').rglob('*R2V*Auto Prompt*.json'))
        self.assertEqual(len(paths), 3)
        for path in paths:
            with self.subTest(workflow=path.name):
                doc = json.loads(path.read_text())
                check_links(self, doc)
                pack = next(n for n in doc['nodes'] if n['type'] == 'MiniMaxH3ReferencePack')
                socket = next(s for s in pack['inputs'] if s['name'] == 'openrouter_api_key')
                link = next(l for l in doc['links'] if l[0] == socket['link'])
                source = next(n for n in doc['nodes'] if n['id'] == link[1])
                self.assertEqual(source['type'], 'PrimitiveString')
                self.assertEqual(source['widgets_values'], [''])
                self.assertEqual(source['widgets_values_named']['value'], '')

    def test_arn_context_and_story_refinements(self):
        # ARN Context Windows + Motion Context Story: landscape preset,
        # chunked decode, latent/sidecar/seed outputs, duration-aware
        # band writer, zero-step defaults (bands ON, upscale OFF).
        import math
        base = ROOT / 'workflows' / 'MiniMax H3'
        ctx = json.loads((base / 'ARN - MiniMax - R2V - Auto Prompt - '
                          'Context Windows 60s.json').read_text())
        story = json.loads((base / 'ARN - MiniMax - R2V - Motion Context '
                            'Story 60s.json').read_text())
        for doc in (ctx, story):
            check_links(self, doc)
            sel = next(n for n in doc['nodes']
                       if n['type'] == 'ResolutionSelector')
            self.assertEqual(sel['widgets_values'],
                             ['9:16 (Portrait Widescreen)', 0.98, 32])
            self.assertEqual(list(sel['widgets_values_named'].values()),
                             sel['widgets_values'])
            # ResolutionSelector formula: mp * 1024^2, snapped to multiple
            scale = math.sqrt(0.98 * 1024 * 1024 / (9 * 16))
            self.assertEqual((round(9 * scale / 32) * 32,
                              round(16 * scale / 32) * 32), (768, 1344))
            for n in doc['nodes']:
                if n['type'] == 'MiniMaxH3ReferenceToVideo':
                    self.assertEqual(n['widgets_values_named']['prompt'], '')
                    # speed preset: match, not max (9 refs at max+2048px
                    # edge measured 191.79s/step on PRO 6000 WK)
                    self.assertEqual(
                        n['widgets_values_named']['ref_image_size'], 'match')
                    self.assertEqual(n['widgets_values'][4], 'match')
            seed = next(n for n in doc['nodes']
                        if n['type'] == 'PrimitiveInt'
                        and n['title'].startswith('SEED'))
            self.assertEqual(seed['widgets_values'][1], 'randomize')
            self.assertTrue(any(n['type'] == 'SaveStringKJ'
                                for n in doc['nodes']))
            vhs = next(n for n in doc['nodes']
                       if n['type'] == 'VHS_VideoCombine')
            self.assertTrue(any(s['name'] == 'filename_prefix'
                                and s['link'] is not None
                                for s in vhs['inputs']))
        nodes = {n['id']: n for n in ctx['nodes']}
        self.assertEqual(
            len([n for n in ctx['nodes']
                 if n['type'] == 'MiniMaxH3ReferenceToVideo']), 7)
        dec = next(n for n in ctx['nodes'] if n['type'] == 'VAEDecodeTiled')
        self.assertEqual(dec['widgets_values'], [1024, 64, 64, 8])
        self.assertFalse(any(n['type'] == 'VAEDecode'
                             for n in ctx['nodes']))
        self.assertFalse(any(n['type'] == 'VHS_BatchManager'
                             for n in ctx['nodes']))
        # AV latent leaf: stock SaveLatent crashes on H3 NestedTensor and
        # must never sit in series; Motion Context saver is a leaf branch
        # off the sampler, decode/upscale wired straight to the sampler.
        self.assertFalse(any(n['type'] == 'SaveLatent'
                             for n in ctx['nodes']))
        save_lat = next(n for n in ctx['nodes']
                        if n['type'] == 'MiniMaxH3MotionContextSaveLatent')
        links = {l[0]: l for l in ctx['links']}
        src = links[save_lat['inputs'][0]['link']]
        self.assertEqual(nodes[src[1]]['type'], 'SamplerCustomAdvanced')
        self.assertEqual(save_lat['widgets_values'][1], 0)  # clip_index auto
        self.assertEqual(save_lat['outputs'][0]['links'], [])
        sampler = nodes[src[1]]
        dst_types = {nodes[links[l][3]]['type']
                     for l in sampler['outputs'][0]['links']}
        self.assertEqual(dst_types, {'MiniMaxH3MotionContextSaveLatent',
                                     'MMH3UltimateUpscale',
                                     'VAEDecodeAudio'})
        # zero-step defaults: bands ON, upscale group bypassed
        self.assertEqual(nodes[231]['widgets_values'], [True])
        self.assertTrue(all(nodes[i]['mode'] == 4 for i in range(199, 210)))
        # preview 640px / 248 frames
        pv = next(n for n in ctx['nodes']
                  if n['type'] == 'ModelPreviewOverrideKJ')
        self.assertEqual(pv['widgets_values'][:5], [640, 92, True, 248, 10])
        # writer: 300s timeout, duration header wired from duration node
        writer = next(n for n in ctx['nodes']
                      if n['type'] == 'OpenRouterSimple')
        self.assertEqual(writer['widgets_values_named']['timeout_seconds'],
                         300)
        self.assertNotIn('60-second take',
                         writer['widgets_values_named']['system_prompt'])
        up = next(s for s in writer['inputs'] if s['name'] == 'user_prompt')
        hdr = nodes[links[up['link']][1]]
        self.assertEqual(hdr['type'], 'StringFormat')
        self.assertIn('TOTAL DURATION', hdr['widgets_values'][0])
        # override indicator present and override box labelled active
        self.assertIn('OVERRIDE ACTIVE', nodes[260]['title'])
        self.assertTrue(any('OVERRIDE STATUS' in (n.get('title') or '')
                            for n in ctx['nodes']))
        # empty Power LoRA labelled, not removed
        pl = next(n for n in ctx['nodes']
                  if n['type'].startswith('Power Lora'))
        self.assertIn('EMPTY by default', pl['title'])

    def test_arn_all_four_comparative_contract(self):
        # All 4 ARN workflows share one recipe where they overlap:
        # 768x1344, ref match, Pika 8-step, Anti-Burn OFF preset on the
        # chained pair, chunked decode + 640/248 preview on the graph
        # pair, catalog entry per file.
        base = ROOT / 'workflows' / 'MiniMax H3'
        names = {
            'ctx': 'ARN - MiniMax - R2V - Auto Prompt - '
                   'Context Windows 60s.json',
            'story': 'ARN - MiniMax - R2V - Motion Context Story 60s.json',
            'nexus': 'ARN - MiniMax - Nexus Story 60s.json',
            'rtx': 'ARN - RTX Upscale Video.json',
        }
        docs = {k: json.loads((base / v).read_text())
                for k, v in names.items()}
        for doc in docs.values():
            check_links(self, doc)
        catalog = json.loads((ROOT / 'catalog.json').read_text())
        files = [e['file'] for e in catalog['workflows']]
        for name in names.values():
            self.assertEqual(
                files.count(f'workflows/MiniMax H3/{name}'), 1, name)
        # graph pair: tiled decode, preview, no plain VAEDecode
        for key in ('ctx', 'story'):
            doc = docs[key]
            dec = next(n for n in doc['nodes']
                       if n['type'] == 'VAEDecodeTiled')
            self.assertEqual(dec['widgets_values'], [1024, 64, 64, 8])
            self.assertFalse(any(n['type'] == 'VAEDecode'
                                 for n in doc['nodes']))
            pv = next(n for n in doc['nodes']
                      if n['type'] == 'ModelPreviewOverrideKJ')
            self.assertEqual(pv['widgets_values'][:5],
                             [640, 92, True, 248, 10])
            self.assertEqual(pv['widgets_values'][5], 'taeh3.safetensors')
        # chained pair: Anti-Burn preset OFF at 0.5 (clips 2+ only)
        story = docs['story']
        pl = next(n for n in story['nodes']
                  if n['type'].startswith('Power Lora'))
        antiburn = [w for w in pl['widgets_values']
                    if isinstance(w, dict) and w.get('lora')]
        self.assertEqual(len(antiburn), 1)
        self.assertEqual(antiburn[0]['lora'],
                         'h3_antiburn_universal_v1.safetensors')
        self.assertFalse(antiburn[0]['on'])
        self.assertEqual(antiburn[0]['strength'], 0.5)
        # story duplicates agree: clips 5, frames 328, ahead 2
        story_state = json.loads(next(
            n for n in story['nodes']
            if n['type'] == 'MiniMaxH3MotionContextStory'
        )['widgets_values'][0])['story']
        self.assertEqual((story_state['clips'], story_state['frames'],
                          story_state['ahead']), (5, 328, 2))
        chain = next(n for n in story['nodes']
                     if n['type'] == 'MiniMaxH3MotionContextChain')
        self.assertEqual(chain['widgets_values'][0], 5)
        # Nexus preset matches the same recipe inside the panel
        nexus = next(n for n in docs['nexus']['nodes']
                     if n['type'] == 'MiniMaxH3MotionContextNexus')
        state = json.loads(nexus['widgets_values'][0])['execState']
        self.assertEqual((state['width'], state['height']), (768, 1344))
        # aspect lock pinned portrait (Aaron standard default): an unlocked
        # preset let clip 2 flip orientation on pod (context_latent mismatch)
        self.assertEqual(state['aspect_lock'], '9:16')
        named = json.loads(nexus['widgets_values_named']['nexus_ui'])
        self.assertEqual(named['execState']['aspect_lock'], '9:16')
        start = next(n for n in docs['nexus']['nodes']
                     if n['type'] == 'MarkdownNote')
        self.assertIn('context_latent is 768x1344',
                      start['widgets_values'][0])
        self.assertEqual((state['frames'], state['segments']), (328, 5))
        self.assertEqual(state['story']['clips'], 5)
        self.assertEqual(state['story']['ahead'], 2)
        self.assertEqual(state['ref_image_size'], 'match')
        self.assertEqual(state['steps'], 8)
        self.assertEqual(state['auto_upscale'], 'approve')
        self.assertEqual(state['frame_rate'], '48')
        loras = {l['name']: l for l in state['loras']}
        self.assertTrue(
            loras['pika_h3_flex_turbo_8step_hd_ref2va.safetensors']
            ['enabled'])
        ab = loras['h3_antiburn_universal_v1.safetensors']
        self.assertFalse(ab['enabled'])
        self.assertEqual(ab['strength_model'], 0.5)
        # RTX utility: meta-batch on both ends, 1.5x ULTRA, audio carried
        rtx = docs['rtx']
        nodes = {n['id']: n for n in rtx['nodes']}
        batch = next(n for n in rtx['nodes']
                     if n['type'] == 'VHS_BatchManager')
        self.assertEqual(batch['widgets_values'], [240])
        rtx_node = next(n for n in rtx['nodes']
                        if n['type'] == 'RTXVideoSuperResolution')
        self.assertEqual(rtx_node['widgets_values'][:3],
                         ['scale by multiplier', 1.5, 'ULTRA'])
        links = {l[0]: l for l in rtx['links']}
        combine = next(n for n in rtx['nodes']
                       if n['type'] == 'VHS_VideoCombine')
        audio_in = next(s for s in combine['inputs']
                        if s['name'] == 'audio')
        self.assertEqual(nodes[links[audio_in['link']][1]]['type'],
                         'VHS_LoadVideo')
        batch_dsts = {nodes[links[l][3]]['type']
                      for l in batch['outputs'][0]['links']}
        self.assertEqual(batch_dsts, {'VHS_LoadVideo', 'VHS_VideoCombine'})

    def test_band_split_robustness_and_status(self):
        # Pod failure: all five band displays identical = every regex
        # extraction empty, fallback fired silently. Splitter must
        # tolerate delimiter variants and status must count missing.
        import re
        base = ROOT / 'workflows' / 'MiniMax H3'
        ctx = json.loads((base / 'ARN - MiniMax - R2V - Auto Prompt - '
                          'Context Windows 60s.json').read_text())
        check_links(self, ctx)
        pats = [n['widgets_values'][0] for n in ctx['nodes']
                if n['type'] == 'RegexExtract']
        self.assertEqual(len(pats), 5)
        variants = ['===BAND %d===', '**===BAND %d===**', '## Band %d:',
                    '[BAND %d]', '===band %d===',
                    '=== BAND %d ===']
        for fmt in variants:
            text = '\n'.join((fmt + '\ncontent %d') % (i, i)
                              for i in range(1, 6))
            got = [re.search(p, text, re.I | re.M | re.S).group(1).strip()
                   for p in pats]
            self.assertEqual(got, [f'content {i}' for i in range(1, 6)],
                             fmt)
        self.assertFalse(any(re.search(p, 'no delimiters here',
                                       re.I | re.M | re.S) for p in pats))
        writer = next(n for n in ctx['nodes']
                      if n['type'] == 'OpenRouterSimple')
        vals = writer['widgets_values_named']
        self.assertEqual(vals['temperature'], 0.2)
        self.assertGreaterEqual(vals['max_tokens'], 16384)
        self.assertIn('OUTPUT FORMAT IS MACHINE-PARSED',
                      vals['system_prompt'])
        self.assertIn('===BAND 5===', vals['system_prompt'])
        status = [n for n in ctx['nodes']
                  if 'BANDS STATUS' in (n.get('title') or '')]
        self.assertTrue(any(n['type'] == 'Display Any (rgthree)'
                            for n in status))
        self.assertTrue(any('BANDS FAILED' in str(n.get('widgets_values'))
                            for n in ctx['nodes']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--schema', type=Path)
    args = parser.parse_args()
    if args.schema:
        SCHEMA = json.loads(args.schema.read_text())
    unittest.main(argv=['test_auto_prompt.py'])
