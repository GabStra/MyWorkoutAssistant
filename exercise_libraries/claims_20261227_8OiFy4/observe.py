from pathlib import Path
import sys,time
from plan_generate import generate,digest
from exercise_library_generator_pkg import movement_trace
out=Path(__file__).resolve().parent
generate.OUT=out
generate.CACHE=out.parent/'recovery_20261227_Wzvj8s'/'cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
model=generate.resolve_llm_endpoint().model
if '--live' in sys.argv:
    call=generate.make_call(generate.build_llm_client(max_retries=2),model)
else:
    def call(messages):return (generate.CACHE/digest([model,messages])).read_text()
from exercise_library_generator_pkg.evidence_recovery import PREFIX
def trace(messages):
    return (out.parent/'shared_20261227_cBG7vh/cache'/digest([model,messages])).read_text()
