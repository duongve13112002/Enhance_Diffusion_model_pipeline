> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# SQLite-P2 profile pins

Command: canonical Python -B -X faulthandler .tmp/r3-merge2-sqlite-20261009/evidence.py. Exact archive/import argv in commands.json. Changes relative to e497e86 come solely from SQLite-P2 (32d68ad) required sqlite_driver=pysqlite3 / sqlite_minimum_version=3.51.3 / sqlite_accepted_risk=null declarations.

| Profile | Old e497e86 pin | New combined pin | SQLite owner paths |
|---|---|---|---|
| configs/dev.yaml | `bb71c1532f8f37352c643e6a38a7612d83d5c4b2f4a5f3880c1d56053f6a3b41` | `89451288d8159339670b0a8cefcf21a658bb25c80731eed86ad71a191fcac489` | correction.store, knowledge.store, requirement_planner, vlm_diagnostic |
| configs/linux-h200.yaml | `f489e43b6c5c2d7614bec78c064dd9c630dfb1692cbd79eb11474d0130106a00` | `f4dc9f617bc572275f7d114d7e2a956d86ac3e30a0c57478f36fbaf81bf28135` | correction.store, knowledge.store, requirement_planner |
| configs/services/correction.example.yaml | `6eebc9b26cdb67aef8c231703807c89dcc0a91b7d7898862de80f7c5e92618c9` | `663bcfd9984a719a04ac241aed5ebb56a57a451fe244ca280a6b33b85e8d2152` | correction.store, requirement_planner |
| configs/external-vllm-omni-flux2-klein-9b.example.yaml | `daf0d56491e7a0a24b7d14d901efa51624b0aeefc340b971ca7a951729bb64bb` | `ca7ea287046b1ce15a739f9f737834572a50175abd183fb18790aaa1edbc2d54` | correction.store, knowledge.store, requirement_planner |
| configs/external-vllm-omni-flux2-klein.example.yaml | `b602961f5f7f6c215a9b7bab08ece77b352562e1cda6f86e85b4fc022c578303` | `6a0cd939e40b6cfef53d0156e093c63e6028ef244ef3c7458b0fc98266c34871` | correction.store, knowledge.store, requirement_planner |
| configs/r1-c06-three-route-evaluation.example.yaml | `5757adf762acb3d1cde540e5c40d713dce99d1f5b1d2ef8515e18fb0f1e7fa50` | `70e19ba53bcdc819dd92ff39c5ffab76a92545916d4fd61fa0f5a41d2b531142` | correction.store, knowledge.store, requirement_planner |
| configs/r1-gemini-planner-e2e.example.yaml | `d14b6d88c446b98f24f71ae09ab9cf369c8088b3bbccd81006937a81a5e326de` | `c6975402d7289bad279397a757e16e1be572158744f578b7a01ddc7a3ac34506` | correction.store, knowledge.store, requirement_planner |
| configs/r1-private-flux-evaluation.example.yaml | `953feffba3164b1f556b05335e995a39ed39bbc85a3d385f01a0037949cbed00` | `3721753df54e8dc846ecd839929662258a3ae10856d5d96f62d543b499536fe5` | correction.store, knowledge.store, requirement_planner |
| configs/r1-white-mug-e2e.example.yaml | `55668ae13be972af14ddd11e2ba20c429bce67cb43b98d4cbd9d1cf1da226b40` | `041492e0a3d2d720d0e7e7e3e54eabaea41ffb6dd61af278591b09290b0861e3` | correction.store, knowledge.store, requirement_planner |
