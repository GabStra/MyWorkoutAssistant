from pathlib import Path
import sys,time
from plan_generate import generate,digest
from exercise_library_generator_pkg import movement_trace
out=Path(__file__).resolve().parent
generate.OUT=out
generate.CACHE=out.parent/'shared_20261227_cBG7vh/cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
model=generate.resolve_llm_endpoint().model
if '--live' in sys.argv:
    call=generate.make_call(generate.build_llm_client(max_retries=2),model)
else:
    def call(messages):return (generate.CACHE/digest([model,messages])).read_text()
if __name__=='__main__':
    for group,path in [('previous','coverage_20261227_aeUkdU/broader'),('fresh','generalization_20261227_WtAeEw')]:
        start=time.monotonic()
        rows=generate.read(out.parent/path/'library.json')['exerciseDefinitions']
        result=movement_trace.collect(rows,call,8)
        print(group,len(rows),len(result),round(time.monotonic()-start,1),flush=True)
        generate.save(group+'-traces.json',result)
