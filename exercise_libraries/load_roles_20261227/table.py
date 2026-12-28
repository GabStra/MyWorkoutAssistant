from compare import read,root
for folder in ('frozen','unseen'):
    rows=read(root/(folder+'-audit.json'))
    def review(v):
        if v['status']=='PASS':return 'Pass'
        if v['peer']:return f"Link to #{v['peer']}"
        return 'Finding' if v['findings'] else 'Question'
    with (root/(folder+'.md')).open('w') as f:
        print(f"# {len(rows)} exercises · {folder} sample\n",file=f)
        print('A question asks for evidence. A finding identifies a potential conflict. A link suggests a duplicate. All three are advisory.\n',file=f)
        print('| # | Exercise | Independent verdict | Before | After | Independent evidence |\n|---:|---|---|---|---|---|',file=f)
        for x in rows:
            v=x['label']
            print(f"| {x['n']} | {x['name']} | {v['verdict']} | {review(x['before'])} | {review(x['after'])} | {v['reason']} |",file=f)
        print('\n## Changed decisions or evidence\n',file=f)
        for x in rows:
            if x['before']==x['after']:continue
            print(f"### {x['n']}. {x['name']}\n",file=f)
            for key in ('before','after'):
                v=x[key]
                print(f"- **{key.title()}** · {review(v)}. {' '.join(v['reasons'])}",file=f)
            print(file=f)
