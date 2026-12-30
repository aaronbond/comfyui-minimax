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
                             ['16:9 (Widescreen)', 0.98, 32])
            self.assertEqual(list(sel['widgets_values_named'].values()),
                             sel['widgets_values'])
            # ResolutionSelector formula: mp * 1024^2, snapped to multiple
            scale = math.sqrt(0.98 * 1024 * 1024 / (16 * 9))
            self.assertEqual((round(16 * scale / 32) * 32,
                              round(9 * scale / 32) * 32), (1344, 768))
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
        # latent saved before upscale/decode: sampler -> SaveLatent -> both
        save_lat = next(n for n in ctx['nodes'] if n['type'] == 'SaveLatent')
        links = {l[0]: l for l in ctx['links']}
        src = links[save_lat['inputs'][0]['link']]
        self.assertEqual(nodes[src[1]]['type'], 'SamplerCustomAdvanced')
        dst_types = {nodes[links[l][3]]['type']
                     for l in save_lat['outputs'][0]['links']}
        self.assertEqual(dst_types,
                         {'MMH3UltimateUpscale', 'VAEDecodeAudio'})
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--schema', type=Path)
    args = parser.parse_args()
    if args.schema:
        SCHEMA = json.loads(args.schema.read_text())
    unittest.main(argv=['test_auto_prompt.py'])
