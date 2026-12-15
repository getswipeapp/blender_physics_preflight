# Muted Material Output fixtures (RPF-08c)

Saved by real Blender 4.2.9 and 4.5.9 on Linux CI. Blender 5.x can't set `mute` on an output node from Python, so these files are how the suite tests a muted output **saved by 4.x and opened in 5.x**.

- Made by `tests/rpf08_child.py -- mutedfix`, on the throwaway branch `rpf-tmp-mutedfix` (deleted), in CI run `49644782833`.
- The branch held this repo's `rpf08_child.py` (mutedfix mode) plus a temporary `run_tests.py` hook. That hook printed each file base64-encoded into the job log, with its SHA-256; the hashes were checked on decode.
- The `mutedfix` record showed the mute flag set as intended in both versions: `[true, false]` for the two-output files, `[true]` for `muted_all_only`.

| File | Outputs (target, emission colour) |
|---|---|
| `muted_cycles.blend` | Cycles (red, active, **muted**) + All (green) |
| `muted_eevee.blend` | EEVEE (red, active, **muted**) + All (green) |
| `muted_all_only.blend` | All (red, active, **muted**) |

SHA-256:

```
8d12d4d3495efe9ee7ae9e7f965c5fa1115b023b7378e222cfc1a3d2dee4e7bc  4.2.9/muted_all_only.blend
287ed454da0dc88dfd64a446201ced10b91b93492c4906aa93b13f14d9ee70aa  4.2.9/muted_cycles.blend
c684544381356bbb0ecae168e70ee015dacbf9576e041fefd237f44a46c081bf  4.2.9/muted_eevee.blend
72732a3fc24100c769f5aaaad8c82c0fbabde3d2c3efc75ae1471895e974215f  4.5.9/muted_all_only.blend
f4416508a17b383ce3754f83e0dbc5b22c1793f6f1e91b380fe52898eb15838c  4.5.9/muted_cycles.blend
da9cf9155c3e3c71f5862df8cf9199a7273ea36618aa8e624097a2e342c89e9d  4.5.9/muted_eevee.blend
```
