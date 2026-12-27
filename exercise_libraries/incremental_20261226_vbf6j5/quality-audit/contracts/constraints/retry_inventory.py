import new_sample as runner
import generate
old=generate.make_call
def make_call(client,model):
 call=old(client,model)
 def invoke(messages):
  if 'whose primary equipment is Weight Vest' in messages[1]['content'] and 'Required JSON candidate schema' in messages[1]['content']:
   messages=[dict(m) for m in messages]
   messages[1]['content']+='\nUse BODY_WEIGHT and BODY_WEIGHT resistance for rep-based wearable loads. Provide a distinct biomechanical estimate of the percentage of body mass actually moved based on supports, limb loading and posture for each. Never default every movement to 100. Use countdown for holds. Return fewer candidates if needed.'
  return call(messages)
 return invoke
generate.make_call=make_call
runner.main()
