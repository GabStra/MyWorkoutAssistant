"""Reuse the verified Ollama BF16 layer and local llama.cpp runner."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler, Request

import numpy as np
from wording_similarity import corpus, score, save

from gemma_gguf import adapt, DIGEST, ADAPTED

OUT = Path(__file__).resolve().parent
SERVER = Path('tools/llama.cpp/llama-server').resolve()
PROMPTS = {
    'similarity': ('task: sentence similarity | query: ', 'task: sentence similarity | query: '),
    'search': ('title: none | text: ', 'task: search result | query: '),
}


def evaluate(base, run):
    local = build_opener(ProxyHandler({}))
    for _ in range(120):
        if run.poll() is not None:
            raise RuntimeError('Model server stopped at startup')
        try:
            with local.open(base + '/health', timeout=2) as response:
                if json.load(response)['status'] == 'ok':
                    break
        except OSError:
            time.sleep(.25)
    else:
        raise TimeoutError('Model did not become ready')
    def encode(texts):
        vectors = []
        for i in range(0, len(texts), 12):
            batch = texts[i:i+12]
            data = json.dumps(dict(input=batch)).encode()
            request = Request(base + '/v1/embeddings', data, {'Content-Type': 'application/json'})
            with local.open(request, timeout=100) as response:
                values = sorted(json.load(response)['data'], key=lambda x: x['index'])
            assert [r['index'] for r in values] == list(range(len(batch)))
            vectors.extend(v['embedding'] for v in values)
        matrix = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        assert matrix.shape == (len(texts), 768) and np.isfinite(norms).all() and (norms > 0).all()
        matrix /= norms
        return matrix

    from score_embeddings import evaluate, OUT as results
    save(results/'gemma1.json', evaluate(lambda texts: encode([PROMPTS['similarity'][0]+t for t in texts])))


if __name__ == '__main__':
    model = adapt(Path(sys.argv[1]).resolve())
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    command = [str(SERVER), '--offline', '--model', str(model), '--embedding', '--device', 'none',
               '--gpu-layers', '0', '--threads', '8', '--threads-batch', '8', '--parallel', '4',
               '--ctx-size', '8192', '--ubatch-size', '2048', '--batch-size', '2048',
               '--host', '127.0.0.1', '--port', str(port)]
    with (OUT / 'gemma-server.log').open('w') as log:
        proc = subprocess.Popen(command, env=dict(os.environ, CUDA_VISIBLE_DEVICES=''), stdout=log, stderr=log)
        try:
            evaluate(f'http://127.0.0.1:{port}', proc)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
