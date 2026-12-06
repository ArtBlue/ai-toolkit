#!/usr/bin/env python3
"""Smoke and long-context test for SubQ (https://docs.subq.ai/).

Standard library only. The key comes from $SUBQ_API_KEY.

  python3 subq_test.py                 # every test, haystacks of 100K and 1M tokens
  python3 subq_test.py --sizes 100000  # cheaper long-context run
  python3 subq_test.py --sizes 100000,1000000,3500000   # near the 4M window
  python3 subq_test.py --only basic,stream

Prices used for the cost line (docs, 2026-12-05): Savant input $0.10 and output
$0.50 per 1M tokens, reasoning billed as output. A 1M-token haystack is about $0.10.
"""
import argparse, json, os, random, sys, time, urllib.request, urllib.error
from pathlib import Path

BASE = "https://api.subq.ai/v1"
SAVANT = "subq-savant-1.4"
SNAP = "subq-snap-1.3"
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6
HERE = Path(__file__).resolve().parent


def api_key():
    if os.environ.get("SUBQ_API_KEY"):
        return os.environ["SUBQ_API_KEY"]
    sys.exit("No SUBQ_API_KEY: create one at https://console.subq.ai/api-keys and export it as SUBQ_API_KEY")


KEY = None


def call(path, body=None, stream=False, timeout=900):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        method="POST" if body is not None else "GET",
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:400]}")
    if stream:
        return resp, t0
    return json.loads(resp.read()), time.time() - t0


def cost(usage):
    if not usage:
        return 0.0
    return usage.get("prompt_tokens", 0) * PRICE_IN + usage.get("completion_tokens", 0) * PRICE_OUT


def chat(messages, **kw):
    body = {"model": SAVANT, "messages": messages, "max_tokens": kw.pop("max_tokens", 2000), **kw}
    return call("/chat/completions", body)


# ---------------------------------------------------------------- tests

def t_models():
    data, dt = call("/models")
    ids = [m.get("id") for m in data.get("data", [])]
    return {"pass": SAVANT in ids or "subq-savant-latest" in ids, "models": ids, "secs": round(dt, 2)}


def t_basic():
    r, dt = chat([{"role": "user", "content": "A bat and a ball cost $1.10 in total. The bat costs $1.00 more than the ball. How much is the ball, in cents? Answer with the number only."}],
                 reasoning_effort="low")
    msg = r["choices"][0]["message"]
    ans = (msg.get("content") or "").strip()
    return {"pass": "5" in ans and "10" not in ans.replace("1.10", ""), "answer": ans,
            "has_reasoning": bool(msg.get("reasoning")), "usage": r.get("usage"),
            "cost": round(cost(r.get("usage")), 5), "secs": round(dt, 2)}


def t_stream():
    body = {"model": SAVANT, "messages": [{"role": "user", "content": "Count from 1 to 5, comma separated."}],
            "max_tokens": 1000, "stream": True, "reasoning_effort": "low"}
    resp, t0 = call("/chat/completions", body, stream=True)
    first_reason = first_content = None
    content, done = "", False
    for raw in resp:
        line = raw.decode().strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            done = True
            break
        delta = (json.loads(payload).get("choices") or [{}])[0].get("delta", {})
        if delta.get("reasoning") and first_reason is None:
            first_reason = time.time() - t0
        if delta.get("content"):
            first_content = first_content or time.time() - t0
            content += delta["content"]
    return {"pass": done and "5" in content, "content": content.strip(), "got_done": done,
            "secs_to_first_reasoning": first_reason and round(first_reason, 2),
            "secs_to_first_content": first_content and round(first_content, 2),
            "secs_total": round(time.time() - t0, 2)}


def t_tools():
    tools = [{"type": "function", "function": {
        "name": "get_order_status", "description": "Look up an order by its number.",
        "parameters": {"type": "object", "properties": {"order_number": {"type": "string"}},
                       "required": ["order_number"]}}}]
    r, dt = chat([{"role": "user", "content": "Where is my order 3876188251?"}], tools=tools, reasoning_effort="low")
    calls = r["choices"][0]["message"].get("tool_calls") or []
    args = json.loads(calls[0]["function"]["arguments"]) if calls else {}
    return {"pass": bool(calls) and args.get("order_number") == "3876188251", "tool_calls": calls,
            "cost": round(cost(r.get("usage")), 5), "secs": round(dt, 2)}


def t_structured():
    schema = {"type": "object", "additionalProperties": False, "required": ["city", "country", "population_millions"],
              "properties": {"city": {"type": "string"}, "country": {"type": "string"},
                             "population_millions": {"type": "number"}}}
    r, dt = chat([{"role": "user", "content": "Give the capital of Armenia and its approximate population."}],
                 response_format={"type": "json_schema", "json_schema": {"name": "city", "strict": True, "schema": schema}},
                 reasoning_effort="low")
    try:
        obj = json.loads(r["choices"][0]["message"]["content"])
        ok = obj.get("city", "").lower() == "yerevan" and set(obj) == set(schema["required"])
    except Exception as e:
        obj, ok = str(e), False
    return {"pass": ok, "object": obj, "cost": round(cost(r.get("usage")), 5), "secs": round(dt, 2)}


def t_snap():
    """Snap is served only at /v1/systemone (Decisions API): one yes/no, one choice, one score."""
    body = {"model": SNAP,
            "state": "Buyer message on an Etsy order: 'My sweater arrived with the print peeling on the sleeve. "
                     "I need a replacement before Christmas or my money back.'",
            "questions": {
                "complaint": {"type": "noul", "instructions": "Is the buyer reporting a problem with the item?"},
                "route": {"type": "choice", "instructions": "What should happen next?",
                          "criteria": {"replace_or_refund": "Offer a replacement or refund",
                                       "shipping_update": "Send a tracking update",
                                       "thank_you": "Thank the buyer, no action needed"}},
                "urgency": {"type": "score", "instructions": "How urgent is a reply?",
                            "criteria": ["Within a week", "Within a day", "Within an hour"]}}}
    r, dt = call("/systemone", body)
    a = r.get("answers", {})
    ok = (a.get("complaint", {}).get("noul", 0) > 0.5
          and a.get("route", {}).get("choice") == "replace_or_refund")
    in_tok = (r.get("usage") or {}).get("input_tokens", 0)
    return {"pass": ok, "answers": a, "cost": round(in_tok * 0.04 / 1e6, 6), "secs": round(dt, 2)}


# ---------------------------------------------------------------- long context

WORDS = ("river stone ledger orchard copper lantern meadow harbor signal velvet quarry thistle "
         "beacon cinder marrow tundra prism walnut saddle ember fjord gallery hinge ivory juniper "
         "kettle lattice mosaic nectar oyster parcel quiver ribbon spindle timber umber vessel "
         "willow yarrow zenith anchor basil canyon dune ferry granite hollow inlet jasper").split()


def haystack(n_tokens, seed):
    rnd = random.Random(seed)
    sents, chars = [], 0
    target = int(n_tokens * 5.2)  # this filler measured 5.2 characters per token (2026-12-05)
    while chars < target:
        s = " ".join(rnd.choice(WORDS) for _ in range(rnd.randint(8, 16))).capitalize() + "."
        sents.append(s)
        chars += len(s) + 1
    return sents


def t_needle(n_tokens):
    """One fact at each of three depths; ask for all three."""
    rnd = random.Random(n_tokens)
    sents = haystack(n_tokens, n_tokens)
    needles = {}
    for depth in (0.1, 0.5, 0.9):
        name = f"vault-{rnd.randint(100, 999)}"
        code = f"{rnd.randint(100000, 999999)}"
        needles[name] = code
        sents.insert(int(len(sents) * depth), f"The access code for {name} is {code}.")
    doc = " ".join(sents)
    q = ("The document above contains access codes for several vaults. List every vault name with its "
         "access code, one per line as name: code. Nothing else.")
    r, dt = chat([{"role": "user", "content": doc + "\n\n" + q}], max_tokens=4000, reasoning_effort="low")
    ans = r["choices"][0]["message"].get("content") or ""
    found = {k: (k in ans and v in ans) for k, v in needles.items()}
    return {"pass": all(found.values()), "found": found, "answer": ans.strip()[:300],
            "prompt_tokens": (r.get("usage") or {}).get("prompt_tokens"),
            "cost": round(cost(r.get("usage")), 4), "secs": round(dt, 1)}


def t_aggregate(n_tokens):
    """Twenty scattered shipments; the answer needs every one of them, not one lookup."""
    rnd = random.Random(n_tokens + 7)
    sents = haystack(n_tokens, n_tokens + 7)
    total = 0
    for i in range(20):
        crates = rnd.randint(3, 40)
        dest = rnd.choice(["Gyumri", "Vanadzor"])
        if dest == "Gyumri":
            total += crates
        sents.insert(rnd.randint(0, len(sents)), f"Shipment {i + 1} sent {crates} crates to {dest}.")
    doc = " ".join(sents)
    q = "Across every shipment mentioned above, how many crates in total went to Gyumri? Reply with the number only."
    r, dt = chat([{"role": "user", "content": doc + "\n\n" + q}], max_tokens=8000, reasoning_effort="high")
    ans = (r["choices"][0]["message"].get("content") or "").strip()
    return {"pass": ans.replace(",", "").strip(". ") == str(total), "expected": total, "answer": ans[:100],
            "prompt_tokens": (r.get("usage") or {}).get("prompt_tokens"),
            "cost": round(cost(r.get("usage")), 4), "secs": round(dt, 1)}


# ---------------------------------------------------------------- runner

def main():
    global KEY
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="100000,1000000", help="haystack sizes in tokens, comma separated")
    ap.add_argument("--only", default="", help="comma list: models,basic,stream,tools,structured,snap,needle,aggregate")
    a = ap.parse_args()
    KEY = api_key()
    sizes = [int(s) for s in a.sizes.split(",") if s]
    est = sum(sizes) * 2 * PRICE_IN
    print(f"Long-context runs: {sizes} tokens, about ${est:.2f} of input.\n")

    tests = [("models", t_models), ("basic", t_basic), ("stream", t_stream), ("tools", t_tools),
             ("structured", t_structured), ("snap", t_snap)]
    for n in sizes:
        tests += [(f"needle_{n}", lambda n=n: t_needle(n)), (f"aggregate_{n}", lambda n=n: t_aggregate(n))]
    only = set(filter(None, a.only.split(",")))
    results, spent = {}, 0.0
    for name, fn in tests:
        if only and name.split("_")[0] not in only:
            continue
        print(f"{name:22s} ", end="", flush=True)
        for attempt in (1, 2):
            try:
                res = fn()
                break
            except Exception as e:
                res = {"pass": False, "error": str(e)[:400]}
                # Savant allows 5M input tokens a minute, so two big haystacks back to back trip it.
                if "429" in str(e) and attempt == 1:
                    print("rate limited, waiting 65s ", end="", flush=True)
                    time.sleep(65)
                else:
                    break
        spent += res.get("cost", 0) or 0
        results[name] = res
        mark = "PASS" if res.get("pass") else "FAIL"
        extra = res.get("error") or {k: res[k] for k in ("secs", "secs_total", "prompt_tokens", "cost") if k in res}
        print(mark, extra)

    out = HERE / "results" / time.strftime("%Y-%m-%d-%H%M%S.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    passed = sum(1 for r in results.values() if r.get("pass"))
    print(f"\n{passed}/{len(results)} passed, about ${spent:.3f} spent. Full results: {out}")


if __name__ == "__main__":
    main()
