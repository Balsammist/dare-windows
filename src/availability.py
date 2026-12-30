"""Summarize the bounded worker history for both desktop frontends."""
def buckets(rows,key,now):
    cells=[3]*96
    for index,(start,end,state,tests,_) in enumerate(rows):
        if state=='off':
            end=rows[index+1][0]-1 if index+1<len(rows) else now
        value='off' if state=='off' else tests.get(key)
        if value is None:
            continue
        first=max(0,95-(now-start)//900)
        last=min(95,95-(now-end)//900)
        for i in range(first,last+1):
            # Within one quarter-hour, stopping Dare must not erase earlier
            # measurements, and a later success must not hide a failure.
            if value == 'off':
                if cells[i] == 3:
                    cells[i] = 2
            elif not value:
                cells[i] = 1
            elif cells[i] != 1:
                cells[i] = 0
    measured=cells.count(0)+cells.count(1)
    uptime=f'{100*cells.count(0)/measured:.1f}%' if measured else '—'
    return cells,uptime+f'   ·   охват {100*measured/96:.1f}%'
