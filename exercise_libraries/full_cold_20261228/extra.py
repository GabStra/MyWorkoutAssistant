def cross(root,read,save,votes,blind,sys):
    disputes=[]
    for i in range(2):
        votes2=read(root/f'cross_{i}.json')
        assert sorted(r['n'] for r in votes2)==sorted(r['n'] for r in read(root/f'extra_{i}.json'))
        for r in votes2:
            initial=votes[r['n']][0]
            if initial['verdict']!=r['verdict'] or bool(initial['target'])!=bool(r['target']):
                disputes.append(blind[r['n']])
            votes[r['n']].append(r)
    if 'third' in sys.argv:
        save(root/'third.json',disputes)
        print(len(disputes))
        exit()
    third=read(root/'third_labels.json')
    assert sorted(r['n'] for r in third)==sorted(r['n'] for r in disputes)
    for r in third:votes[r['n']].append(r)
    for n,labels in votes.items():
        b=blind[n]
        if b['setup'] and b['execution']:assert len(labels) in (2,3)
        for r in labels:
            assert r['verdict'] in ('ok','uncertain','issue','incomplete') and (r['verdict']=='ok' or r['reason'])
            assert (r['verdict']=='incomplete')== (not (b['setup'] and b['execution'])),r
