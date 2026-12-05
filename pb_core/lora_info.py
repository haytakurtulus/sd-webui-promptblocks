"""'Create block from LoRA' assistant, step 1 (design notes section 47): read what is known about a LoRA
file LOCALLY and build a draft block. Pure Python: no gradio, no WebUI, no torch / safetensors imports,
never a network request. Nothing here writes a file. No public function raises on broken input.

Sources (every one optional; a missing or broken one is skipped with a reason, never an exception):
  civitai  <stem>.civitai.info   (Civitai Helper)   model.name / type / tags, trainedWords, baseModel
  user     <stem>.json           (Forge user data)  activation text, preferred weight, ...
  header   safetensors header __metadata__          ss_tag_frequency (else ss_datasets), ss_dataset_dirs,
                                                    ss_output_name, ...
  preview  <stem>.preview.png (and Forge's other preview names)
  stem     the file name without extension (always)

LoRA name in the drafted <lora:NAME:w> tag: the file STEM. Forge (extensions-builtin/sd_forge_lora,
networks.process_network_files) registers every file under both its stem and its alias
(`ss_output_name`, else the stem) in `available_network_aliases`, and load_networks() resolves the prompt
name there (a case-sensitive dict lookup); an alias shared by two files becomes "forbidden" and then only
the stem resolves (`available_networks[stem]`). The stem therefore resolves in every case the alias does,
plus the collision case, and does not depend on the `lora_preferred_name` setting (that setting only
decides what the Extra Networks cards insert). "Already used" detection is case-sensitive like Forge and
accepts the stem and, reported separately, the alias.

Section 48 (end of the file): Civitai page / search links for the LoRAs of a block form (lora_links),
resolved like Forge (forge_resolver); .civitai.info reads cached by (path, mtime, size).
"""

import json
import math
import os
import re
import struct
import threading
import unicodedata
import urllib.parse

from . import lora as lora_mod
from . import parser, suggest

KINDS = ("character", "style", "concept", "clothing", "unknown")
# Civitai model.tags priority (section 47): character > clothing > style > concept; "poses" counts as concept.
_CIVITAI_ORDER = (("character", "character"), ("clothing", "clothing"), ("style", "style"),
                  ("concept", "concept"), ("poses", "concept"))
# Category words per kind (whole words of an existing category name, plural "s" allowed) and the fallback.
_CATEGORY_WORDS = {
    "character": ("character",),
    "style": ("style",),
    "clothing": ("outfit", "clothing"),
    "concept": ("concept", "pose"),
}
_DEFAULT_CATEGORY = {"character": "PCharacter", "style": "PStyle", "clothing": "POutfit",
                     "concept": "PConcept"}

MAX_HEADER = 64 * 1024 * 1024      # safetensors header length cap (bytes)
MAX_SIDECAR = 32 * 1024 * 1024     # .civitai.info / .json size cap (bytes)
NAME_LEN = 24                      # drafted block name length cap
NAME_TAG_SHARE = 0.80              # heuristic: name-like tag in >= 80% of the images
LOOK_TAG_SHARE = 0.60              # hair / eye colour tags in >= 60% of the images
TAG_JOINER = ", "                  # tags inside one line of the drafted Text
LINE_JOINER = ",\n"                # one trigger entry per line; the comma keeps the last tag of a line
                                   # and the first tag of the next apart (a newline alone is only whitespace)

_PREVIEW_SUFFIXES = (".preview.png", ".preview.jpg", ".preview.jpeg", ".preview.webp",
                     ".png", ".jpg", ".jpeg", ".webp")

_COLOURS = (r"(?:(?:light|dark|pale|deep)[ -])?"
            r"(?:blonde|platinum blonde|black|brown|red|blue|green|purple|pink|white|grey|gray|silver|orange"
            r"|yellow|aqua|violet|multicolored|two-tone|gradient|streaked)")
_LOOK_TAG = re.compile(r"^" + _COLOURS + r" (?:hair|eyes)$")
# Tags that are never a character's name (frequent in any character dataset).
_COMMON_TAGS = frozenset("""
1girl 1boy 1other solo multiple_girls 2girls 3girls multiple_boys 2boys male_focus female_focus
looking_at_viewer smile blush open_mouth closed_mouth parted_lips teeth tongue
breasts large_breasts medium_breasts small_breasts huge_breasts cleavage navel collarbone bare_shoulders
long_hair short_hair medium_hair very_long_hair bangs blunt_bangs hair_between_eyes sidelocks ahoge
twintails ponytail braid hair_ornament hairclip hairband hair_ribbon hair_bow ribbon bow
jewelry earrings necklace thighhighs dress skirt shirt gloves jacket long_sleeves short_sleeves
simple_background white_background grey_background upper_body cowboy_shot full_body portrait
standing sitting lying outdoors indoors day night sky cloud
masterpiece best_quality high_quality absurdres highres lowres anime realistic photorealistic
monochrome greyscale comic
virtual_youtuber horns tail wings elf freckles mole dark_skin animal_ears pointy_ears fang
""".split())
_GENERIC_ENDINGS = (" hair", " eyes", " breasts", " background", " quality", " focus", " ears", " horns",
                    " tail", " wings", " skin", " female", " male")
_COUNT_TAG = re.compile(r"^\d+(?:girl|boy|other)s?$")
# <lora:NAME:...> / <lyco:NAME:...>; the name exactly as written (Forge looks it up case-sensitively).
_LORA_NAME = re.compile(r"<(?:lora|lyco):([^:<>\r\n]+)", re.IGNORECASE)
_BAD_STEM = re.compile(r"[<>:]")
# Letters NFKD cannot reduce to ASCII (Turkish dotless i etc.), transliterated before NFKD.
_TRANSLIT = str.maketrans({"ı": "i", "İ": "I", "ş": "s", "Ş": "S", "ğ": "g", "Ğ": "G", "ç": "c", "Ç": "C",
                           "ö": "o", "Ö": "O", "ü": "u", "Ü": "U", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O",
                           "đ": "d", "Đ": "D", "ß": "ss", "ẞ": "SS", "æ": "ae", "Æ": "Ae", "œ": "oe",
                           "Œ": "Oe"})
_UNESCAPED_PAREN = re.compile(r"(?<!\\)([()])")
_TRIGGER_GROUP = re.compile(r"(?<!\\)\(([^()\\]*)\)")
_WEIGHT = re.compile(r":\s*[-+]?(?:\d|\.\d)")


# ---------------------------------------------------------------- small helpers

def _source(ok, reason="", **fields):
    entry = {"ok": bool(ok), "reason": reason}
    entry.update(fields)
    return entry


def _json(text):
    # (value, ok). Bad JSON and absurd nesting (RecursionError) are both "not valid JSON".
    try:
        return json.loads(text), True
    except (ValueError, RecursionError):
        return None, False


def _whole(value):
    # Positive whole number from an int, an integral finite float or a decimal string, else None.
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        value = int(value)
    elif isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            return None
    if not isinstance(value, int) or value <= 0:
        return None
    return value


def _read_sidecar_json(path):
    # (data, reason): data is a dict or None. Never raises.
    try:
        if not os.path.isfile(path):
            return None, "not found"
        size = os.path.getsize(path)
        if size > MAX_SIDECAR:
            return None, f"file too large ({size} bytes)"
        with open(path, "rb") as f:
            raw = f.read()
    except (OSError, ValueError) as e:
        return None, f"cannot read ({e.__class__.__name__})"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "not UTF-8"
    data, ok = _json(text)
    if not ok:
        return None, "bad JSON"
    if not isinstance(data, dict):
        return None, "not a JSON object"
    return data, ""


def _str(value):
    return value.strip() if isinstance(value, str) else ""


def _str_list(value):
    if not isinstance(value, list):
        return []
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def _dict(value):
    return value if isinstance(value, dict) else {}


def read_header(path):
    """(metadata_dict, reason) from a safetensors file: only the 8-byte little-endian header length and
    the JSON header are read (length capped at MAX_HEADER), never the tensors. metadata is None when the
    header cannot be used, {} plus a reason when it has no "__metadata__". Never raises."""
    # Only str / PathLike: open() would treat an int as a file descriptor of this process.
    if not isinstance(path, (str, os.PathLike)):
        return None, "invalid path"
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) < 8:
                return None, "file too short for a safetensors header"
            (length,) = struct.unpack("<Q", head)
            if length > MAX_HEADER:
                return None, f"header length {length} is over the {MAX_HEADER} byte cap"
            raw = f.read(length)
    except (OSError, ValueError, TypeError) as e:
        return None, f"cannot read ({e.__class__.__name__})"
    if len(raw) < length:
        return None, "header truncated"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "header is not UTF-8"
    header, ok = _json(text)
    if not ok:
        return None, "header is not valid JSON"
    if not isinstance(header, dict):
        return None, "header is not a JSON object"
    meta = header.get("__metadata__")
    if not isinstance(meta, dict) or not meta:
        return {}, "header has no __metadata__"
    return meta, ""


def _is_emoticon(tag):
    # "^_^", "o_o", ">_<": no letters, or at most 3 characters. Underscores in them are not spaces.
    t = tag.strip()
    return len(t) <= 3 or not re.search(r"[A-Za-z]", t)


def _spaces(tag):
    # Training-tag underscores -> spaces ("blonde_hair" -> "blonde hair"), emoticons kept.
    return tag if _is_emoticon(tag) else tag.replace("_", " ")


def _norm_tag(tag):
    # Comparison key of a tag: "\(" -> "(", "_" -> " " (not in emoticons), lower case, spaces collapsed.
    t = tag.strip().replace("\\(", "(").replace("\\)", ")")
    return re.sub(r"\s+", " ", _spaces(t).lower()).strip()


def _escape(tag):
    # Training tags (plain text by nature): every unescaped parenthesis escaped for WebUI prompt syntax,
    # "saber (fate)" -> "saber \(fate\)"; already escaped ones stay.
    return _UNESCAPED_PAREN.sub(r"\\\1", tag)


def _escape_trigger(tag):
    # Trigger words may hold intentional emphasis, so only the "name (series)" pattern is escaped: a
    # balanced group without ":number" that directly follows a word (or an earlier such group) inside the
    # tag. "florence nightingale (trick or treatment) (fate)" -> both groups escaped; "(masterpiece:1.2)",
    # a group starting the tag and half groups split by commas ("(anime coloring") stay as written.
    out, pos, escaped_end = [], 0, -1
    for m in _TRIGGER_GROUP.finditer(tag):
        before = tag[:m.start()].rstrip()
        follows = bool(before) and (re.match(r"\w", before[-1]) is not None or before.endswith("\\)")
                                    or len(before) == escaped_end)
        if follows and not _WEIGHT.search(m.group(1)):
            out.append(tag[pos:m.start()] + "\\(" + m.group(1) + "\\)")
            pos = escaped_end = m.end()
    return "".join(out) + tag[pos:]


def _parse_json_field(value):
    # A metadata field that is either a JSON string or already parsed. (value or None, ok).
    if isinstance(value, str):
        return _json(value)
    return value, value is not None


def _datasets_frequency(meta):
    # (tag frequency {folder: {tag: n}}, {folder: img_count}) from kohya's ss_datasets (dataset_config
    # LoRAs): [{"tag_frequency": {image_dir: {...}}, "subsets": [{"image_dir", "img_count"}, ...]}, ...].
    datasets, ok = _parse_json_field(meta.get("ss_datasets"))
    raw, dirs = {}, {}
    if not ok or not isinstance(datasets, list):
        return raw, dirs
    for ds in datasets:
        if not isinstance(ds, dict):
            continue
        for folder, tags in _dict(ds.get("tag_frequency")).items():
            if isinstance(folder, str) and isinstance(tags, dict):
                raw.setdefault(folder, {}).update(tags)
        subsets = ds.get("subsets") if isinstance(ds.get("subsets"), list) else []
        for sub in subsets:
            if isinstance(sub, dict) and isinstance(sub.get("image_dir"), str):
                dirs[sub["image_dir"]] = {"img_count": sub.get("img_count")}
    return raw, dirs


def _tag_frequency(meta):
    # ({display tag: share of images 0..1}, number of images, reason). Never raises.
    raw, ok = _parse_json_field(meta.get("ss_tag_frequency"))
    source = "ss_tag_frequency"
    dirs, dirs_ok = _parse_json_field(meta.get("ss_dataset_dirs"))
    dirs = dirs if dirs_ok and isinstance(dirs, dict) else {}
    if meta.get("ss_tag_frequency") is None:
        raw, dirs = _datasets_frequency(meta)
        source = "ss_datasets"
        if not raw:
            return {}, 0, "no ss_tag_frequency"
    elif not ok:
        return {}, 0, "ss_tag_frequency is not valid JSON"
    if not isinstance(raw, dict):
        return {}, 0, f"{source} is not an object"
    counts, display, total = {}, {}, 0
    for folder, tags in raw.items():
        if not isinstance(tags, dict):
            continue
        clean = {}
        for tag, n in tags.items():
            n = _whole(n) if not isinstance(n, str) else None
            if not isinstance(tag, str) or n is None:
                continue
            shown = _spaces(lora_mod.strip_lora_tags(tag).strip())
            key = _norm_tag(shown)
            if not key:
                continue
            clean[key] = clean.get(key, 0) + n
            display.setdefault(key, shown)
        if not clean:
            continue
        images = _whole(_dict(dirs.get(folder)).get("img_count") if isinstance(folder, str) else None)
        if images is None:
            images = max(clean.values())  # best guess: the most frequent tag is in (nearly) every image
        total += images
        for key, n in clean.items():
            counts[key] = counts.get(key, 0) + min(n, images)
    if not total:
        return {}, 0, f"{source} is empty"
    return {display[k]: n / total for k, n in counts.items()}, total, ""


# ---------------------------------------------------------------- read_lora

def _empty_info(path, reason):
    info = {"path": path, "stem": "", "folder": "", "file_ok": False, "file_reason": reason}
    for key in ("civitai", "user", "header", "preview"):
        info[key] = _source(False, reason)
    return info


def read_lora(path):
    """Everything known locally about the LoRA file at `path`, as a dict. Never raises.

    {"path", "stem", "folder", "file_ok", "file_reason",
     "civitai": {ok, reason, name, type, tags, trained_words, base_model},
     "user":    {ok, reason, activation_text, preferred_weight, description, notes, sd_version,
                 negative_text},
     "header":  {ok, reason, output_name, title, num_images, tag_frequency, tag_images, tag_reason},
     "preview": {ok, reason, path}}
    """
    try:
        path = os.fspath(path)
        if not isinstance(path, str) or "\0" in path or not path:
            raise ValueError
        path = os.path.abspath(path)
    except (TypeError, ValueError):
        return _empty_info(str(path) if isinstance(path, str) else "", "invalid path")
    folder, file_name = os.path.split(path)
    stem, ext = os.path.splitext(file_name)
    base = os.path.join(folder, stem)
    file_ok = os.path.isfile(path)
    info = {"path": path, "stem": stem, "folder": folder,
            "file_ok": file_ok, "file_reason": "" if file_ok else "file not found"}

    data, reason = _read_sidecar_json(base + ".civitai.info")
    if data is None:
        info["civitai"] = _source(False, reason, name="", type="", tags=[], trained_words=[], base_model="")
    else:
        model = _dict(data.get("model"))
        info["civitai"] = _source(True, "", name=_str(model.get("name")), type=_str(model.get("type")),
                                  tags=[t.lower() for t in _str_list(model.get("tags"))],
                                  trained_words=_str_list(data.get("trainedWords")),
                                  base_model=_str(data.get("baseModel")))

    data, reason = _read_sidecar_json(base + ".json")
    if data is None:
        info["user"] = _source(False, reason, activation_text="", preferred_weight=None, description="",
                               notes="", sd_version="", negative_text="")
    else:
        info["user"] = _source(True, "", activation_text=_str(data.get("activation text")),
                               preferred_weight=data.get("preferred weight"),
                               description=_str(data.get("description")), notes=_str(data.get("notes")),
                               sd_version=_str(data.get("sd version")),
                               negative_text=_str(data.get("negative text")))

    empty_header = dict(output_name="", title="", num_images=None, tag_frequency={}, tag_images=0,
                        tag_reason="")
    if ext.lower() != ".safetensors":
        info["header"] = _source(False, "not a .safetensors file", **empty_header)
    elif not file_ok:
        info["header"] = _source(False, "file not found", **empty_header)
    else:
        meta, reason = read_header(path)
        if not meta:
            info["header"] = _source(False, reason, **empty_header)
        else:
            freq, images, tag_reason = _tag_frequency(meta)
            info["header"] = _source(True, "", output_name=_str(meta.get("ss_output_name")),
                                     title=_str(meta.get("modelspec.title")),
                                     num_images=_whole(meta.get("ss_num_train_images")),
                                     tag_frequency=freq, tag_images=images, tag_reason=tag_reason)

    info["preview"] = _source(False, "not found", path=None)
    for suffix in _PREVIEW_SUFFIXES:
        candidate = base + suffix
        if os.path.isfile(candidate):
            info["preview"] = _source(True, "", path=candidate)
            break
    return info


def _clean_info(info):
    # The fields classify / draft_block use, type-checked: any dict (or None) from anywhere is safe.
    info = _dict(info)
    civ, user, header, preview = (_dict(info.get(k)) for k in ("civitai", "user", "header", "preview"))
    freq = {}
    for tag, share in _dict(header.get("tag_frequency")).items():
        if (isinstance(tag, str) and tag.strip() and not isinstance(share, bool)
                and isinstance(share, (int, float)) and math.isfinite(share)):
            freq[tag] = min(max(float(share), 0.0), 1.0)
    return {
        "stem": info.get("stem") if isinstance(info.get("stem"), str) else "",
        "file_ok": info.get("file_ok") is not False,
        "file_reason": _str(info.get("file_reason")),
        "civitai": {"ok": civ.get("ok") is True, "reason": _str(civ.get("reason")),
                    "name": _str(civ.get("name")), "type": _str(civ.get("type")),
                    "tags": [t.lower() for t in _str_list(civ.get("tags"))],
                    "trained_words": _str_list(civ.get("trained_words")),
                    "base_model": _str(civ.get("base_model"))},
        "user": {"ok": user.get("ok") is True, "reason": _str(user.get("reason")),
                 "activation_text": _str(user.get("activation_text")),
                 "preferred_weight": user.get("preferred_weight")},
        "header": {"ok": header.get("ok") is True, "reason": _str(header.get("reason")),
                   "output_name": _str(header.get("output_name")), "tag_frequency": freq},
        "preview": {"ok": preview.get("ok") is True, "reason": _str(preview.get("reason")),
                    "path": preview.get("path") if isinstance(preview.get("path"), str) else None},
    }


# ---------------------------------------------------------------- classify

def _is_look_tag(tag):
    return _LOOK_TAG.match(_norm_tag(tag)) is not None


def _looks_like_name(tag):
    key = _norm_tag(tag)
    if not key or key.replace(" ", "_") in _COMMON_TAGS or _COUNT_TAG.match(key) or _is_look_tag(tag):
        return False
    if "(" in key:
        return True
    return not key.endswith(_GENERIC_ENDINGS)


def _name_tag(freq):
    # (tag, share) of the best name-like tag in >= NAME_TAG_SHARE of the images, or (None, 0).
    found = [(("(" in _norm_tag(t)), share, t) for t, share in freq.items()
             if share >= NAME_TAG_SHARE and _looks_like_name(t)]
    if not found:
        return None, 0
    _, share, tag = max(found, key=lambda x: (x[0], x[1], -len(x[2]), x[2]))
    return tag, share


def _look_tags(freq):
    # Hair / eye colour tags in >= LOOK_TAG_SHARE of the images, most frequent first.
    found = [(share, t) for t, share in freq.items() if share >= LOOK_TAG_SHARE and _is_look_tag(t)]
    return [t for _, t in sorted(found, key=lambda x: (-x[0], x[1]))]


def classify(info):
    """(kind, reason): kind in KINDS, reason a short English sentence for the user.
    Civitai model.tags / model.type first (character > clothing > style > concept, "poses" -> concept),
    else the training-tag heuristic, else "unknown". Never raises."""
    info = _clean_info(info)
    civ = info["civitai"]
    if civ["ok"]:
        tags = set(civ["tags"])
        for tag, kind in _CIVITAI_ORDER:
            if tag in tags:
                return kind, f"Civitai tags: {tag}"
        if civ["type"].lower() == "poses":
            return "concept", "Civitai type: Poses"
    freq = info["header"]["tag_frequency"]
    if freq:
        tag, share = _name_tag(freq)
        if tag and _look_tags(freq):
            return "character", f"Training tags: '{tag}' in {round(share * 100)}% of images"
        return "unknown", "No Civitai kind tag, and the training tags do not look like one character"
    return "unknown", "No Civitai kind tag and no training tags"


# ---------------------------------------------------------------- draft_block helpers

def _split_tags(text):
    # Tags of a text (LoRA tags removed), split on commas, line breaks and "||" (a separator some Civitai
    # authors write between trigger groups), stripped, empties dropped.
    text = lora_mod.strip_lora_tags(text) if isinstance(text, str) else ""
    return [t.strip() for t in re.split(r"[,\r\n]|\|\|", text) if t.strip()]


def _dedupe(tags, skip=()):
    seen = {_norm_tag(t) for t in skip}
    out = []
    for t in tags:
        key = _norm_tag(t)
        if key and key not in seen:
            seen.add(key)
            out.append(t)
    return out


def _ascii_words(text):
    ascii_text = unicodedata.normalize("NFKD", text.translate(_TRANSLIT)).encode("ascii", "ignore").decode()
    return [w for w in re.split(r"[^A-Za-z0-9]+", ascii_text) if w]


def _camel(text, max_len, prefix):
    # CamelCase name matching parser.NAME_PATTERN, or None if no ASCII letter / digit is left.
    words = _ascii_words(text)
    if not words:
        return None
    name = ""
    for w in words:
        part = w[0].upper() + w[1:]
        if name and len(name) + len(part) > max_len:
            break
        name += part
    if not name[0].isalpha():
        name = prefix + name
    name = name[:max_len]
    return name if parser.is_valid_name(name) else None


def _unique(name, taken, max_len):
    # name, name_2, name_3, ... not in `taken` (case-insensitive), never longer than max_len.
    lower = {t.lower() for t in taken if isinstance(t, str)}
    if name.lower() not in lower:
        return name
    i = 2
    while True:
        suffix = f"_{i}"
        candidate = name[:max_len - len(suffix)] + suffix
        if candidate.lower() not in lower:
            return candidate
        i += 1


def _clean_title(title):
    # "Saber (Fate) [Illustrious] | v2" -> "Saber": bracketed parts and anything after "|" dropped.
    t = title.split("|")[0]
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}", " ", t)
    return t if re.search(r"[A-Za-z0-9]", t) else title


def block_name(info, blocks):
    """Drafted block name: Civitai model.name or the file stem, reduced to NAME_PATTERN (CamelCase,
    at most NAME_LEN characters, "Lora" prefix if it would start with a digit), unique against `blocks`."""
    info = _clean_info(info)
    name = None
    for source in (info["civitai"]["name"], info["stem"]):
        if source:
            name = _camel(_clean_title(source), NAME_LEN, "Lora")
            if name:
                break
    return _unique(name or "LoraBlock", blocks if isinstance(blocks, dict) else {}, NAME_LEN)


def lora_weight(info):
    """Forge "preferred weight" if it is a number > 0 that does not round to 0, else 1. Formatted plainly
    with at most 3 decimals ("0.8", "1", never an exponent)."""
    w = _clean_info(info)["user"]["preferred_weight"]
    if isinstance(w, str):
        try:
            w = float(w)
        except ValueError:
            w = None
    if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
        return "1"
    text = f"{float(w):.3f}".rstrip("0").rstrip(".")
    return "1" if text in ("", "0") else text


def stem_problem(stem):
    """Why a file stem cannot be written as <lora:STEM:w> ("" if it can)."""
    if not isinstance(stem, str) or not stem:
        return "the file name is empty"
    if _BAD_STEM.search(stem):
        return "the file name contains <, > or :"
    if stem != stem.strip():
        return "the file name starts or ends with a space"
    return ""


def lora_names(info):
    """Names a prompt may use for this LoRA: [stem] plus the header alias (ss_output_name) if different
    (case-sensitive, like Forge)."""
    info = _clean_info(info)
    names = [info["stem"]] if info["stem"] else []
    alias = info["header"]["output_name"]
    if alias and alias not in names:
        names.append(alias)
    return names


def used_lora_names(blocks):
    """{LoRA name exactly as written: sorted block names} for every <lora:NAME:...> / <lyco:...> in any
    block's LoRA field, text, sub-block texts and ADetailer texts. One pass over the blocks."""
    used = {}
    if not isinstance(blocks, dict):
        return used
    for bname, block in blocks.items():
        if not isinstance(block, dict):
            continue
        try:
            texts = [t for _, t in suggest.reference_texts(block)]
        except Exception:  # hand-edited data in a shape the helpers do not expect
            texts = [block.get("text")]
        texts.append(lora_mod.block_lora(block) or "")
        for text in texts:
            for m in _LORA_NAME.finditer(text if isinstance(text, str) else ""):
                users = used.setdefault(m.group(1), [])
                if bname not in users:
                    users.append(bname)
    return {k: sorted(v, key=str) for k, v in used.items()}


def used_by_detail(info, blocks, used=None):
    """(blocks using the stem, blocks using only the alias), both sorted. Case-sensitive like Forge."""
    used = used_lora_names(blocks) if used is None else used
    stem = _clean_info(info)["stem"]
    by_stem = set(used.get(stem, [])) if stem else set()
    by_alias = set()
    for alias in lora_names(info):
        if alias != stem:
            by_alias.update(used.get(alias, []))
    return sorted(by_stem, key=str), sorted(by_alias - by_stem, key=str)


def used_by(info, blocks, used=None):
    """Sorted block names that already use this LoRA by stem or alias."""
    by_stem, by_alias = used_by_detail(info, blocks, used)
    return sorted(set(by_stem) | set(by_alias), key=str)


def _category_words(category):
    # "PCharacter" -> ["p", "character"], "my_Outfits2" -> ["my", "outfits", "2"].
    return [w.lower() for w in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", category)]


def choose_category(kind, blocks):
    """Existing category with a whole word (CamelCase / non-letters split, plural "s" allowed) of `kind`
    that has the most blocks (ties: case-insensitive alphabetical), else the default P<Kind> name.
    "" for kind "unknown"."""
    words = _CATEGORY_WORDS.get(kind) if isinstance(kind, str) else None
    if not words:
        return ""
    wanted = set(words) | {w + "s" for w in words}
    counts = suggest.category_counts(blocks) if isinstance(blocks, dict) else {}
    matching = [(-n, c.lower(), c) for c, n in counts.items()
                if isinstance(c, str) and wanted & set(_category_words(c))]
    return min(matching)[2] if matching else _DEFAULT_CATEGORY[kind]


def _trigger_lines(info):
    # Every trigger entry as a tag list, in order: the user-edited activation text first (if any), then every
    # trainedWords entry. Entries without a usable tag (e.g. only a LoRA tag) count as missing. Civitai Helper
    # fills Forge's "activation text" with all trainedWords joined; such an activation text is the
    # trainedWords list itself and is not repeated.
    words = [t for t in (_split_tags(w) for w in info["civitai"]["trained_words"]) if t]
    activation = _split_tags(info["user"]["activation_text"])
    if activation and words:
        if [_norm_tag(t) for t in activation] == [_norm_tag(t) for w in words for t in w]:
            activation = []
    return ([activation] if activation else []) + words


def _text_lines(lines):
    # Section 47 (user decision 2026-12-06): nothing is lost. A tag is dropped only when exactly the same
    # tag (after _norm_tag) already appeared earlier (an earlier line, or earlier in the same line); a line
    # left empty is dropped. Returns the lines as tag lists.
    seen, out = set(), []
    for line in lines:
        kept = []
        for tag in line:
            key = _norm_tag(tag)
            if key and key not in seen:
                seen.add(key)
                kept.append(tag)
        if kept:
            out.append(kept)
    return out


# ---------------------------------------------------------------- draft_block

def draft_block(info, kind, blocks, others_base=None, duplicate_stem=False):
    """Draft block for the form: {name, category, text, lora, subs, thumb_source, notes}.
    `subs` is always [] (user decision 2026-12-06: drafts make no sub-blocks). `text`: every trigger entry
    on its own line (tags ", "-joined), only exact repeats of earlier tags dropped, in WebUI prompt syntax
    (see _escape_trigger / _escape). `others_base`: optional base model names of the other LoRAs (e.g. the
    ones the blocks use); a note is added when this LoRA's Civitai baseModel differs from the most common
    of them. `duplicate_stem`: list_loras found another file with the same stem. Nothing is written
    anywhere; never raises."""
    info = _clean_info(info)
    blocks = blocks if isinstance(blocks, dict) else {}
    kind = kind if kind in KINDS else "unknown"
    notes = []
    stem = info["stem"]
    problem = stem_problem(stem)
    lora_tag = "" if problem else f"<lora:{stem}:{lora_weight(info)}>"
    if problem:
        notes.append(f"LoRA field left empty: {problem}, so it cannot be written as <lora:...>.")
    if duplicate_stem is True:
        notes.append("Another LoRA file has the same name; Forge loads only one of them.")

    lines = [[_escape_trigger(t) for t in line] for line in _text_lines(_trigger_lines(info))]
    if not lines:
        # No trigger words at all: guessed from the training tags (name-like tag; plus hair / eye colour
        # tags for a character), fully escaped.
        freq = info["header"]["tag_frequency"]
        tag, _ = _name_tag(freq)
        guessed = ([tag] if tag else []) + (_look_tags(freq) if kind == "character" else [])
        lines = [[_escape(t) for t in line] for line in _text_lines([guessed])]
        if lines:
            notes.append("No trigger words: the Text is guessed from the training tags; check it.")
    text = LINE_JOINER.join(TAG_JOINER.join(line) for line in lines)
    if not text:
        notes.append("No trigger words found: write the Text yourself.")

    by_stem, by_alias = used_by_detail(info, blocks)
    if by_stem:
        notes.append("LoRA already used by block " + ", ".join(map(str, by_stem)) + ".")
    if by_alias:
        notes.append(f"LoRA already used via its alias '{info['header']['output_name']}' by block "
                     + ", ".join(map(str, by_alias)) + ".")
    base = info["civitai"]["base_model"]
    if base and isinstance(others_base, (list, tuple, set, frozenset)):
        common = {}
        for b in others_base:
            if isinstance(b, str) and b:
                common[b] = common.get(b, 0) + 1
        if common:
            top = max(sorted(common), key=lambda b: common[b])
            if base != top:
                notes.append(f"Base model {base} differs from the usual {top} (information only).")
    for key, label in (("civitai", "Civitai info"), ("user", "Forge metadata (.json)"),
                       ("header", "File header"), ("preview", "Preview image")):
        src = info[key]
        if not src["ok"]:
            notes.append(f"{label} skipped: {src['reason'] or 'not available'}.")
    if not info["file_ok"]:
        notes.append(f"LoRA file: {info['file_reason'] or 'not found'}.")
    if kind not in _CATEGORY_WORDS:
        notes.append("Kind unknown: choose a category yourself.")

    return {
        "name": block_name(info, blocks),
        "category": choose_category(kind, blocks),
        "text": text,
        "lora": lora_tag,
        "subs": [],
        "thumb_source": info["preview"]["path"],
        "notes": notes,
    }


# ---------------------------------------------------------------- list_loras

def list_loras(root, blocks=None, aliases=None):
    """[{"path", "stem", "used_by", "used_via_alias", "duplicate_stem"}] of every *.safetensors file under
    `root` (subfolders too, symlinked folders followed once), sorted by path (case-insensitive).
    "path" is relative with "/". No file is opened.

    `aliases`: optional {stem: alias} (e.g. from Forge's in-memory `networks.available_networks`,
    {name: entry.alias}); without it only the stem is matched. "used_by": blocks using the stem or the
    alias (case-sensitive like Forge); "used_via_alias": the ones that use only the alias.
    "duplicate_stem": another listed file has the same stem (Forge loads only one of them).
    Every entry has its own lists. [] if root does not exist. Never raises."""
    used = used_lora_names(blocks)
    aliases = aliases if isinstance(aliases, dict) else {}
    try:
        if not isinstance(root, (str, os.PathLike)) or not os.path.isdir(root):
            return []
        root = os.path.abspath(root)
    except (TypeError, ValueError):
        return []
    found, seen_dirs = [], set()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True, onerror=lambda e: None):
        real = os.path.realpath(dirpath)
        if real in seen_dirs:
            dirnames[:] = []
            continue
        seen_dirs.add(real)
        for fn in filenames:
            stem, ext = os.path.splitext(fn)
            if ext.lower() == ".safetensors":
                found.append((os.path.relpath(os.path.join(dirpath, fn), root).replace(os.sep, "/"), stem))
    stem_count = {}
    for _, stem in found:
        stem_count[stem] = stem_count.get(stem, 0) + 1
    result = []
    for rel, stem in found:
        by_stem = set(used.get(stem, []))
        alias = aliases.get(stem)
        by_alias = set(used.get(alias, [])) - by_stem if isinstance(alias, str) and alias != stem else set()
        result.append({"path": rel, "stem": stem, "used_by": sorted(by_stem | by_alias, key=str),
                       "used_via_alias": sorted(by_alias, key=str), "duplicate_stem": stem_count[stem] > 1})
    result.sort(key=lambda e: (e["path"].lower(), e["path"]))
    return result


# ---------------------------------------------------------------- Civitai page buttons (section 48)
# One button per LoRA of the block form. Only URLs below https://civitai.com are produced and nothing is
# fetched: the user's browser opens the link when the button is clicked.

CIVITAI_ROOT = "https://civitai.com"
CIVITAI_INFO_SUFFIX = ".civitai.info"
MAX_LINK_NAMES = 50                # names per /promptblocks/lora_links request
MAX_CIVITAI_ID = 2 ** 53 - 1       # larger "ids" are not real Civitai ids (and not exact in JS numbers)
LINK_KINDS = ("page", "search", "missing")
_CACHE_LIMIT = 4096


def civitai_id(value):
    """A Civitai id: a JSON integer 1..MAX_CIVITAI_ID, else None (bools, floats, strings, 0, negatives,
    huge numbers are no ids)."""
    if type(value) is not int or not 0 < value <= MAX_CIVITAI_ID:
        return None
    return value


def civitai_page_url(model_id, version_id):
    """https://civitai.com/models/<modelId>?modelVersionId=<id>, or "" unless both are ids (civitai_id)."""
    model_id, version_id = civitai_id(model_id), civitai_id(version_id)
    if model_id is None or version_id is None:
        return ""
    return f"{CIVITAI_ROOT}/models/{model_id}?modelVersionId={version_id}"


def civitai_search_url(query):
    """https://civitai.com/search/models?query=<query>, the query fully percent-encoded (UTF-8)."""
    return f"{CIVITAI_ROOT}/search/models?query=" + urllib.parse.quote(query if isinstance(query, str) else "",
                                                                       safe="")


def civitai_info_url(data):
    """(page url or "", reason) from a parsed .civitai.info object: top-level "modelId" and "id" (the
    model version)."""
    if not isinstance(data, dict):
        return "", "not a JSON object"
    url = civitai_page_url(data.get("modelId"), data.get("id"))
    return (url, "") if url else ("", "no valid model / version id")


class CivitaiCache:
    """Page URLs read from .civitai.info files, cached by (path, mtime, size): an edited file is read
    again. Thread-safe; bounded (cleared when it grows past _CACHE_LIMIT entries)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._data = {}
        self.reads = 0  # number of files actually read (for tests)

    def url(self, info_path):
        """(page url or "", reason). Never raises."""
        try:
            st = os.stat(info_path)
        except (OSError, ValueError, TypeError):
            return "", "no .civitai.info file"
        key = (st.st_mtime_ns, st.st_size)
        with self._lock:
            hit = self._data.get(info_path)
        if hit is not None and hit[0] == key:
            return hit[1]
        data, reason = _read_sidecar_json(info_path)
        result = civitai_info_url(data) if data is not None else ("", ".civitai.info " + reason)
        with self._lock:
            self.reads += 1
            if len(self._data) >= _CACHE_LIMIT:
                self._data.clear()
            self._data[info_path] = (key, result)
        return result


_DEFAULT_CACHE = CivitaiCache()


def names_in_texts(texts):
    """Distinct LoRA names (<lora:NAME:...> / <lyco:NAME:...>, exactly as written) of `texts` in order
    (the block form's LoRA field, Text, sub-block texts, ADetailer texts), at most MAX_LINK_NAMES.
    Mirrors the JS in promptblocks_30_tab.js (formLoraNames)."""
    out, seen = [], set()
    for text in texts if isinstance(texts, (list, tuple)) else ():
        for m in _LORA_NAME.finditer(text if isinstance(text, str) else ""):
            name = m.group(1)
            if name not in seen:
                seen.add(name)
                out.append(name)
                if len(out) >= MAX_LINK_NAMES:
                    return out
    return out


def _entry_path(entry):
    # Forge's NetworkOnDisk has .filename; plain strings are accepted too (tests, the devtools fake map).
    path = entry if isinstance(entry, str) else getattr(entry, "filename", None)
    return path if isinstance(path, str) and path else None


def forge_resolver(available, aliases, forbidden=()):
    """name -> LoRA file path or None, the way Forge's networks.load_networks() looks a prompt name up:
    a name whose lower-case form is a forbidden alias (an alias shared by two files) resolves only as a
    file stem (`available`), any other name in `aliases` (stems and aliases). Case-sensitive. The dicts
    are Forge's in-memory `available_networks`, `available_network_aliases`, `forbidden_network_aliases`
    (values NetworkOnDisk or path strings); they are read at call time, never copied."""
    available = available if isinstance(available, dict) else {}
    aliases = aliases if isinstance(aliases, dict) else {}
    forbidden = forbidden if isinstance(forbidden, (dict, set, frozenset, list, tuple)) else ()

    def resolve(name):
        if not isinstance(name, str) or not name:
            return None
        table = available if name.lower() in forbidden else aliases
        return _entry_path(table.get(name))
    return resolve


def lora_link(name, resolve, cache=None):
    """{name, kind, url, title} for one LoRA name. kind "page" (Civitai page from <stem>.civitai.info),
    "search" (file found, no usable Civitai info: Civitai search for the file stem) or "missing" (no such
    LoRA file; url ""). Never raises."""
    cache = cache if isinstance(cache, CivitaiCache) else _DEFAULT_CACHE
    try:
        path = resolve(name) if callable(resolve) else None
    except Exception:  # a broken lookup must not break the form
        path = None
    path = path if isinstance(path, str) and path else None
    try:
        found = path is not None and os.path.isfile(path)
    except (OSError, ValueError, TypeError):
        found = False
    if not found:
        return {"name": name, "kind": "missing", "url": "", "title": f"{name}\nLoRA file not found"}
    base, _ = os.path.splitext(path)
    stem = os.path.basename(base)
    url, reason = cache.url(base + CIVITAI_INFO_SUFFIX)
    if url:
        return {"name": name, "kind": "page", "url": url, "title": f"{name}\nOpen the Civitai page"}
    return {"name": name, "kind": "search", "url": civitai_search_url(stem),
            "title": f"{name}\nNo Civitai page known ({reason}): search Civitai for “{stem}”"}


def lora_links(names, resolve, cache=None):
    """Body of POST /promptblocks/lora_links: [lora_link(...)] for the distinct string names of `names`
    in order, at most MAX_LINK_NAMES (other entries ignored). Never raises."""
    out, seen = [], set()
    for name in names if isinstance(names, (list, tuple)) else ():
        if not isinstance(name, str) or not name or name in seen:
            continue
        seen.add(name)
        out.append(lora_link(name, resolve, cache))
        if len(out) >= MAX_LINK_NAMES:
            break
    return out
