import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import sleep
from urllib.request import urlopen

from info.data import RAW, config, now

cfg = config()
folder = RAW / now.strftime("%Y%m%dT%H%M%S")
folder.mkdir(parents=True)


if len(sys.argv) > 1:
    source = Path(sys.argv[1])
    if source.suffix not in (".csv", ".parquet"):
        raise ValueError(source)
    shutil.copyfile(source, folder / ("daily" + source.suffix))
    (folder / "source.json").write_text(
        json.dumps({"source": source.name, "acquired": now.isoformat(), "config": cfg})
    )
    (folder / "complete").touch()
    print(folder)
    sys.exit()
base = "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_abc=/"
services = {
    "CFFEX": "CffexFuturesService.getCffexFuturesDailyKLine",
    "default": "InnerFuturesNewService.getDailyKLine",
}
meta = {
    "source": base,
    "services": services,
    "acquired": now.isoformat(),
    "config": cfg,
}
(folder / "source.json").write_text(json.dumps(meta, indent=2))


def download(pair):
    contract, key = pair
    service = services[key]
    for retry in range(4):
        try:
            with urlopen(f"{base}{service}?symbol={contract}", timeout=20) as response:
                raw = response.read()
            json.loads(raw.split(b"var _abc=(")[1].split(b");")[0])
            (folder / f"{contract}.{key}.jsonp").write_bytes(raw)
            return
        except (OSError, ValueError, IndexError) as e:
            if retry == 3:
                print(contract, e, flush=True)
                return contract
            sleep(2**retry)


contracts = [
    (f"{s}{y % 100:02}{m:02}", key)
    for s in cfg["markets"]
    for y in range(int(cfg["start"][:4]), int(cfg["end"][:4]) + 2)
    for m in range(1, 13)
    for key in services
    if key == "default" or key == cfg["markets"][s]
]
with ThreadPoolExecutor(5) as pool:
    failures = list(filter(None, pool.map(download, contracts)))
if failures:
    raise RuntimeError(failures)
(folder / "complete").touch()
print(folder)
