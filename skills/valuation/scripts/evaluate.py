#!/usr/bin/env python3
"""按城市、区县、地址、面积调用估值接口，并下载评估报告。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

URL = "https://dpi.yunfangdata.com/dpi/execute?code=CMBZPEKD4YPB8UHG"
REPORT_URL = "https://dpi.yunfangdata.com/dpi/execute?code=9WRUL5AS6MSO7QVT"
FIXED = {
    "accountExternalId": "358f5eb811074b81998b10561af618b2",
    "houseType": "住宅",
    "mode": "自动",
}
REPORT_FIXED = {
    "accountExternalId": FIXED["accountExternalId"],
    "reportTemplate": "standard-R",
    "attachmentType": "评估报告",
}
REQUEST_TIMEOUT = 8
TIME_BUDGET = 18
DEFAULT_LIMIT = 40

PRIMARY = {
    "cityName": ("cityname", "city", "城市", "市", "城市名称", "所在城市", "所属城市"),
    "districtName": (
        "districtname",
        "district",
        "区",
        "区县",
        "区县名称",
        "行政区",
        "行政区划",
        "行政区域",
        "区域",
        "所在区",
        "所在区县",
        "所属区",
        "所属区县",
    ),
    "address": (
        "address",
        "地址",
        "坐落",
        "坐落地址",
        "房屋坐落",
        "房屋地址",
        "房产地址",
        "详细地址",
        "物业地址",
        "证载地址",
        "产权地址",
        "房屋坐落地址",
    ),
    "area": ("area", "面积", "建筑面积", "建面", "建筑面积㎡"),
}
FALLBACK = {
    "address": ("小区", "小区名称", "楼盘", "楼盘名称"),
}
FIELDS = ("cityName", "districtName", "address", "area")
RESULT_COLUMNS = (
    "序号",
    "城市",
    "区县",
    "地址",
    "面积",
    "状态",
    "单价",
    "总价",
    "小区",
    "建成年",
    "估价日期",
    "说明",
    "报告",
)


def https_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    if context.cert_store_stats().get("x509_ca", 0) > 0:
        return context
    for candidate in (
        os.environ.get("SSL_CERT_FILE"),
        "/etc/ssl/cert.pem",
        "/private/etc/ssl/cert.pem",
    ):
        if candidate and os.path.isfile(candidate):
            context.load_verify_locations(candidate)
            break
    return context


def open_request(request, timeout: float, url: str):
    host = urlparse(url).hostname or ""
    if host.lower() in {"127.0.0.1", "localhost", "::1"}:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout, context=https_context())


def norm_header(name: str) -> str:
    text = str(name or "").strip().lower().replace("\u3000", "")
    text = text.replace("㎡", "").replace("m²", "").replace("m2", "")
    return re.sub(r"[\s_\-（）()\[\]【】:：/\\.,，]", "", text)


def alias_lookup(groups: dict[str, tuple[str, ...]]) -> dict[str, str]:
    lookup = {}
    for field, names in groups.items():
        for name in names:
            lookup[norm_header(name)] = field
    return lookup


PRIMARY_LOOKUP = alias_lookup(PRIMARY)
FALLBACK_LOOKUP = alias_lookup(FALLBACK)


def map_keys(raw: dict, lookup: dict[str, str], into: dict) -> None:
    for key, value in raw.items():
        field = lookup.get(norm_header(str(key)))
        if field and field not in into and str(value).strip():
            into[field] = value


def halfwidth(text: str) -> str:
    chars = []
    for char in text:
        if "０" <= char <= "９":
            chars.append(chr(ord(char) - 65248))
        elif char == "．":
            chars.append(".")
        else:
            chars.append(char)
    return "".join(chars)


def parse_area(value) -> int | float:
    if isinstance(value, bool) or value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError("缺少面积")
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = halfwidth(str(value)).strip().replace("\u3000", "").replace(",", "").replace("，", "").replace(" ", "")
        text = re.sub(r"(平方米|平米|平方|㎡|m²|m2|平)$", "", text, flags=re.IGNORECASE)
        if not text:
            raise ValueError("面积为空")
        number = float(text)
    if number <= 0 or number > 100000:
        raise ValueError(f"面积不是有效数字：{value}")
    return int(number) if number.is_integer() else round(number, 2)


def clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\u3000", " ")).strip()


def normalize_city(name: str) -> str:
    name = clean_text(name)
    if not name or name.endswith(("市", "州", "盟", "地区")):
        return name
    return name + "市"


def normalize_district(name: str) -> str:
    name = clean_text(name)
    if name in {"浦东", "浦东新"}:
        return "浦东新区"
    if not name or name.endswith(("区", "县", "旗", "市")):
        return name
    return name + "区"


def split_region(address: str) -> tuple[str, str]:
    text = clean_text(address)
    text = re.sub(r"^[\u4e00-\u9fff]{2,12}?(?:省|自治区)", "", text)
    matched = re.match(
        r"^(?P<city>[\u4e00-\u9fff]{2,12}?市)(?P<district>[\u4e00-\u9fff]{1,16}?(?:新区|区|县|旗))",
        text,
    )
    if matched:
        return matched.group("city"), matched.group("district")
    for name in ("北京", "上海", "天津", "重庆"):
        if not text.startswith(name):
            continue
        rest = text[len(name) :]
        if rest.startswith("市"):
            rest = rest[1:]
        district = re.match(r"^(?P<district>[\u4e00-\u9fff]{1,16}?(?:新区|区|县|旗))", rest)
        if district:
            return name + "市", district.group("district")
    return "", ""


def prepare_row(raw: dict, index: int) -> dict:
    picked: dict = {}
    map_keys(raw, PRIMARY_LOOKUP, picked)
    map_keys(raw, FALLBACK_LOOKUP, picked)
    address = clean_text(picked.get("address", ""))
    city = normalize_city(str(picked.get("cityName", "")))
    district = normalize_district(str(picked.get("districtName", "")))
    if address and (not city or not district):
        parsed_city, parsed_district = split_region(address)
        city = city or parsed_city
        district = district or parsed_district
    row = {
        "index": index,
        "cityName": city,
        "districtName": district,
        "address": address,
        "area": "",
        "skip": "",
    }
    labels = {"cityName": "城市", "districtName": "区县", "address": "地址"}
    missing = [labels[name] for name in ("cityName", "districtName", "address") if not row[name]]
    if missing:
        row["skip"] = "缺少" + "、".join(missing)
        return row
    try:
        row["area"] = parse_area(picked.get("area"))
    except (TypeError, ValueError) as exc:
        row["skip"] = str(exc)
    return row


def decode_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_markdown(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not any(cells):
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell or "-") for cell in cells):
            continue
        rows.append(cells)
    if len(rows) < 2:
        raise ValueError("表格至少要有表头和一行数据")
    header, body = rows[0], rows[1:]
    items = []
    for cells in body:
        if not any(cells):
            continue
        items.append({header[i]: cells[i] if i < len(cells) else "" for i in range(len(header))})
    return items


def parse_delimited(text: str) -> tuple[list[dict], list[str], list[list[str]]]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(text.splitlines(), dialect=dialect))
    header: list[str] | None = None
    items: list[dict] = []
    data_rows: list[list[str]] = []
    for row in rows:
        if not any(str(cell).strip() for cell in row):
            continue
        if header is None:
            header = [str(cell).strip() for cell in row]
            continue
        width = len(header)
        padded = [str(cell) for cell in row] + [""] * max(0, width - len(row))
        cells = padded[:width]
        data_rows.append(cells)
        items.append({header[i]: cells[i] for i in range(width)})
    if not header:
        raise ValueError("表格没有表头")
    return items, header, data_rows


def load_source(path: Path) -> tuple[list[dict], str, list[str] | None, list[list[str]] | None]:
    text = decode_text(path).strip()
    if not text:
        raise ValueError("输入文件是空的")
    if text[0] in "[{":
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("rows", data.get("data", [data]))
        if not isinstance(data, list):
            raise ValueError("JSON 需要是数组，或包含 rows 的对象")
        items = []
        for item in data:
            if not isinstance(item, dict):
                raise ValueError("JSON 数组里的每一项都要是对象")
            items.append(item)
        return items, "json", None, None
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if first.startswith("|"):
        return parse_markdown(text), "markdown", None, None
    items, header, data_rows = parse_delimited(text)
    return items, "csv", header, data_rows


def payload_for(row: dict) -> dict:
    body = dict(FIXED)
    body.update(
        {
            "cityName": row["cityName"],
            "districtName": row["districtName"],
            "address": row["address"],
            "area": row["area"],
        }
    )
    return body


def call_api(body: dict, url: str = URL) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with open_request(request, REQUEST_TIMEOUT, URL) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return {"status": "ERROR", "text": f"{type(exc).__name__}: {exc}"}
    if not raw.strip():
        return {"status": "ERROR", "text": "接口返回空内容"}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"status": "ERROR", "text": "接口返回不是 JSON"}
    if not isinstance(parsed, dict):
        return {"status": "ERROR", "text": "接口返回不是 JSON 对象"}
    return parsed


def progress_path(output: Path) -> Path:
    return output.with_suffix(".progress.jsonl")


def load_progress(path: Path, digest: str, total: int) -> dict[int, dict]:
    if not path.exists() or path.stat().st_size == 0:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"meta": True, "digest": digest, "rows": total}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return {}
    done: dict[int, dict] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return load_progress(path, digest, total)
    try:
        meta = json.loads(lines[0])
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name} 无法读取，删除后重跑") from exc
    if not meta.get("meta") or meta.get("digest") != digest:
        raise ValueError(f"{path.name} 属于另一批输入。换一个 --output，或删除该 progress 后再跑")
    for line in lines[1:]:
        if not line.strip():
            continue
        item = json.loads(line)
        done[int(item["index"])] = item
    return done


def append_progress(path: Path, item: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def result_item(row: dict, response: dict | None, error: str) -> dict:
    return {
        "index": row["index"],
        "cityName": row["cityName"],
        "districtName": row["districtName"],
        "address": row["address"],
        "area": row["area"],
        "response": response or {},
        "error": error,
    }


def csv_row(item: dict) -> list:
    response = item.get("response") or {}
    status = response.get("status") or ("SKIPPED" if item.get("error") else "")
    message = item.get("error") or response.get("text") or ""
    return [
        item["index"],
        item.get("cityName", ""),
        item.get("districtName", ""),
        item.get("address", ""),
        item.get("area", ""),
        status,
        response.get("price", ""),
        response.get("totalPrice", ""),
        response.get("communityName") or "",
        response.get("buildYear") or "",
        response.get("priceDate") or "",
        message,
        report_cell(item),
    ]


def log_path_for(output: Path) -> Path:
    return output.with_name("valuation.log")


def priced_path_for(input_path: Path) -> Path:
    return input_path.with_name(f"{input_path.stem}.priced.csv")


def log_exchange(output: Path, index: int, payload: dict, response: dict, kind: str = "") -> None:
    tag = f"{kind} " if kind else ""
    request_line = f"index={index} {tag}request={json.dumps(payload, ensure_ascii=False)}"
    response_line = f"index={index} {tag}response={json.dumps(response, ensure_ascii=False)}"
    print(request_line)
    print(response_line)
    path = log_path_for(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(request_line + "\n" + response_line + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def price_cells(item: dict | None) -> tuple[str, str]:
    response = (item or {}).get("response") or {}
    if response.get("status") != "OK":
        return "", ""
    price = response.get("price")
    total = response.get("totalPrice")
    return ("" if price is None else price), ("" if total is None else total)


def write_priced_csv(
    input_path: Path,
    header: list[str],
    data_rows: list[list[str]],
    done: dict[int, dict],
) -> Path:
    target = priced_path_for(input_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([*header, "单价", "总价"])
        for index, cells in enumerate(data_rows):
            price, total = price_cells(done.get(index))
            writer.writerow([*cells, price, total])
        handle.flush()
        os.fsync(handle.fileno())
    return target


def write_csv(output: Path, done: dict[int, dict]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(RESULT_COLUMNS)
        for index in sorted(done):
            writer.writerow(csv_row(done[index]))
        handle.flush()
        os.fsync(handle.fileno())


def format_line(item: dict) -> str:
    response = item.get("response") or {}
    status = response.get("status") or ("SKIPPED" if item.get("error") else "")
    message = item.get("error") or response.get("text") or ""
    parts = [
        str(item["index"]),
        status,
        f"city={item.get('cityName', '')}",
        f"district={item.get('districtName', '')}",
        f"area={item.get('area', '')}",
        f"price={response.get('price', '')}",
        f"total={response.get('totalPrice', '')}",
        f"community={response.get('communityName') or ''}",
        f"year={response.get('buildYear') or ''}",
        f"address={item.get('address', '')}",
    ]
    if message:
        parts.append(f"message={message}")
    report = item.get("report") or {}
    if report.get("path"):
        parts.append(f"report={report['path']}")
    elif report.get("text"):
        parts.append(f"report={report['text']}")
    return "\t".join(parts)


def report_cell(item: dict) -> str:
    report = item.get("report") or {}
    if report.get("status") == "OK" and report.get("path"):
        return str(report["path"])
    return str(report.get("text") or "")


def report_pending(item: dict) -> bool:
    response = item.get("response") or {}
    if response.get("status") != "OK":
        return False
    report = item.get("report") or {}
    if report.get("status") == "ERROR":
        return False
    estate_id = str(response.get("externalId") or "").strip()
    if not estate_id:
        return not report
    path = Path(str(report.get("path") or ""))
    return not (report.get("status") == "OK" and path.is_file())


def safe_filename(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", text).strip(" ._")
    return cleaned[:60] or "report"


def download_pdf(file_url: str, dest: Path) -> None:
    request = urllib.request.Request(file_url, method="GET")
    with open_request(request, REQUEST_TIMEOUT, file_url) as response:
        data = response.read()
    if not data.startswith(b"%PDF"):
        raise ValueError("下载内容不是 PDF")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


def save_report(item: dict, output: Path) -> None:
    response = item.get("response") or {}
    estate_id = str(response.get("externalId") or "").strip()
    if response.get("status") != "OK" or not estate_id:
        if response.get("status") == "OK":
            item["report"] = {"status": "ERROR", "text": "缺少 externalId"}
        return
    payload = dict(REPORT_FIXED)
    payload["estateId"] = estate_id
    parsed = call_api(payload, REPORT_URL)
    log_exchange(output, item["index"], payload, parsed, "report")
    file_url = str(parsed.get("fileUrl") or "").strip()
    if not file_url:
        item["report"] = {
            "status": "ERROR",
            "estateId": estate_id,
            "text": str(parsed.get("text") or parsed.get("status") or "接口没有返回 fileUrl"),
        }
        return
    name = safe_filename(str(response.get("communityName") or estate_id))
    dest = output.parent / "reports" / f"{item['index']}_{name}.pdf"
    try:
        download_pdf(file_url, dest)
    except Exception as exc:
        item["report"] = {
            "status": "ERROR",
            "estateId": estate_id,
            "fileUrl": file_url,
            "text": f"{type(exc).__name__}: {exc}",
        }
        return
    item["report"] = {
        "status": "OK",
        "estateId": estate_id,
        "fileUrl": file_url,
        "path": dest.as_posix(),
    }
    print(f"index={item['index']} report_file={dest.as_posix()}")


def summarize(done: dict[int, dict], total: int, with_report: bool) -> tuple[int, int, int, int | None]:
    failed = skipped = 0
    for item in done.values():
        response = item.get("response") or {}
        status = response.get("status") or ""
        if status == "SKIPPED" or (item.get("error") and not status):
            skipped += 1
        elif status != "OK":
            failed += 1
    missing = next(
        (
            index
            for index in range(total)
            if index not in done or (with_report and report_pending(done[index]))
        ),
        None,
    )
    return len(done), failed, skipped, missing


def run(input_path: Path, output_path: Path, start: int, limit: int, with_report: bool) -> int:
    items, kind, header, data_rows = load_source(input_path)
    if not items:
        print("失败：输入里没有数据行")
        return 2
    prepared = [prepare_row(item, index) for index, item in enumerate(items)]
    digest = hashlib.sha256(input_path.read_bytes()).hexdigest()[:16]
    store = progress_path(output_path)
    try:
        done = load_progress(store, digest, len(prepared))
    except ValueError as exc:
        print(f"失败：{exc}")
        return 2
    started = time.monotonic()
    calls = 0
    for row in prepared:
        if row["index"] < start:
            continue
        existing = done.get(row["index"])
        if existing is not None and not (with_report and report_pending(existing)):
            continue
        if existing is None:
            if row["skip"]:
                item = result_item(row, {"status": "SKIPPED", "text": row["skip"]}, row["skip"])
            else:
                if calls >= limit or time.monotonic() - started >= TIME_BUDGET:
                    break
                calls += 1
                payload = payload_for(row)
                response = call_api(payload)
                log_exchange(output_path, row["index"], payload, response)
                error = "" if response.get("status") == "OK" else str(response.get("text") or response.get("status") or "")
                item = result_item(row, response, error)
            done[row["index"]] = item
            append_progress(store, item)
            write_csv(output_path, done)
        else:
            item = existing
        if with_report and report_pending(item):
            if time.monotonic() - started >= TIME_BUDGET:
                break
            save_report(item, output_path)
            append_progress(store, item)
            write_csv(output_path, done)
    write_csv(output_path, done)
    if kind == "csv" and header is not None and data_rows is not None:
        priced = write_priced_csv(input_path, header, data_rows, done)
        print(f"priced={priced}")
    exchange_log = log_path_for(output_path)
    if exchange_log.is_file():
        print(f"log={exchange_log}")
    report_dir = output_path.parent / "reports"
    if report_dir.is_dir():
        print(f"reports={report_dir.as_posix()}")
    recorded, failed, skipped, missing = summarize(done, len(prepared), with_report)
    if len(prepared) <= 30:
        for index in sorted(done):
            print(format_line(done[index]))
    else:
        print(f"明细共 {recorded} 行，见 {output_path}")
    print(f"summary done={recorded} failed={failed} skipped={skipped} total={len(prepared)} output={output_path}")
    if missing is None:
        if not with_report and any(report_pending(item) for item in done.values()):
            print("ask_report=yes")
            print("本轮结束。向用户提问：是否需要出评估报告？不要再调用工具。")
        print("complete=yes")
        return 0
    print(f"next_start={missing}")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="循环调用固定房产估值接口")
    parser.add_argument("--input", required=True, help="JSON、CSV、TSV 或 Markdown 表格")
    parser.add_argument("--output", required=True, help="结果 CSV")
    parser.add_argument("--start", type=int, default=0, help="从这一行继续，含本行")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="这一次最多请求多少条")
    parser.add_argument("--report", action="store_true", help="估值完成后下载评估报告")
    args = parser.parse_args(argv)
    if args.start < 0 or args.limit <= 0:
        parser.error("--start 不能小于 0，--limit 要大于 0")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    input_path = Path(args.input)
    output_path = Path(args.output)
    if not input_path.is_file():
        print(f"失败：找不到输入文件 {input_path}")
        return 2
    try:
        return run(input_path, output_path, args.start, args.limit, args.report)
    except (OSError, json.JSONDecodeError, csv.Error, ValueError) as exc:
        print(f"失败：{exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
