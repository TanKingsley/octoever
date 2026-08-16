"""文本分块 + BM25 关键词检索。"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

_DEFAULT_CHUNK_SIZE = 500
_DEFAULT_CHUNK_OVERLAP = 50

_FILE_TYPE_STRATEGY = {
    "csv": "row", "xlsx": "row", "xls": "row",
    "pdf": "recursive", "docx": "recursive", "doc": "recursive",
    "md": "recursive", "txt": "recursive",
    "jpg": "ocr", "jpeg": "ocr", "png": "ocr", "bmp": "ocr", "tiff": "ocr", "tif": "ocr",
}


# ── 分词 ──

def _tokenize(text: str) -> list[str]:
    """简单中文+英文分词。"""
    tokens = []
    for part in re.split(r'[^一-鿿\w]+', text.lower()):
        if not part:
            continue
        if re.search(r'[一-鿿]', part):
            tokens.extend(list(part))
        else:
            tokens.extend(part.split())
    return tokens


# ── BM25 ──

class _BM25:
    """BM25 关键词检索器（零依赖）。"""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self._docs: list[list[str]] = []
        self._avgdl: float = 0
        self._df: dict[str, int] = {}
        self._idf: dict[str, float] = {}

    def index(self, documents: list[str]) -> None:
        """构建索引。"""
        self._docs = [_tokenize(d) for d in documents]
        if not self._docs:
            return
        self._avgdl = sum(len(d) for d in self._docs) / len(self._docs)
        self._df = {}
        for doc in self._docs:
            for token in set(doc):
                self._df[token] = self._df.get(token, 0) + 1
        N = len(self._docs)
        self._idf = {t: max(0, (N - df + 0.5) / (df + 0.5)) for t, df in self._df.items()}

    def search(self, query: str, top_k: int = 3) -> list[tuple[int, float]]:
        """检索，返回 (doc_index, score) 列表。"""
        if not self._docs:
            return []
        q_tokens = _tokenize(query)
        scores: list[tuple[int, float]] = []
        for i, doc in enumerate(self._docs):
            doc_len = len(doc)
            score = 0.0
            for token in q_tokens:
                if token not in self._df:
                    continue
                tf = doc.count(token)
                idf = self._idf.get(token, 0)
                score += idf * (tf * (self.k1 + 1)) / (tf + self.k1 * (1 - self.b + self.b * doc_len / self._avgdl))
            if score > 0:
                scores.append((i, score))
        scores.sort(key=lambda x: -x[1])
        return scores[:top_k]


# ── 分块 ──

def _split_chunks(text: str, chunk_size: int = _DEFAULT_CHUNK_SIZE,
                  overlap: int = _DEFAULT_CHUNK_OVERLAP, strategy: str = "auto",
                  file_type: str = "", delimiter: str = "") -> list[str]:
    # 自动选择：根据文件类型选最佳策略
    if strategy == "auto":
        strategy = _FILE_TYPE_STRATEGY.get(file_type, "recursive")

    # 表格类：每行一个 chunk，带表头上下文
    if strategy == "row":
        lines = text.strip().split("\n")
        chunks = []
        headers = ""
        for line in lines:
            line = line.strip()
            if not line:
                continue
            if line.startswith("Q: "):
                chunks.append(line)
            elif line.startswith("A: "):
                if chunks:
                    chunks[-1] = chunks[-1] + "\n" + line
            elif line.startswith("## Sheet:"):
                headers = line
            elif " | " in line:
                if headers and not chunks:
                    chunks.append(headers + "\n" + line)
                else:
                    chunks.append(line)
            else:
                chunks.append(line)
        return chunks or [text[:chunk_size]]

    # 自定义分隔符：对用户输入的符号做智能处理
    if strategy == "delimiter" and delimiter:
        pat = _resolve_delimiter(delimiter)
        parts = re.split(pat, text)
        chunks = [p.strip() for p in parts if p.strip() and len(p.strip()) >= 2]
        if chunks:
            logger.info(f"分隔符分块: pattern={delimiter}, 产生 {len(chunks)} 块")
            return chunks
        logger.info("分隔符分块无结果，降级为 recursive")

    # Recursive / Fixed / delimiter-fallback → 统一走语义分块
    # 「固定大小」也按 chunk_size 为参考、保证语句完整，块大小在 chunk_size 上下浮动
    return _smart_split(text, chunk_size, overlap)


def _smart_split(text: str, chunk_size: int, overlap: int = 0, min_ratio: float = 0.25) -> list[str]:
    min_chunk_size = int(chunk_size * min_ratio)
    """先分句再拼块，保证语义完整。"""
    if chunk_size <= 0 or overlap < 0:
        raise ValueError("chunk_size必须大于0，overlap不能为负数")
    if overlap >= chunk_size:
        raise ValueError("overlap 不能大于等于 chunk_size")
    if min_chunk_size >= chunk_size:
        raise ValueError("min_chunk_size 必须小于 chunk_size")

    text = text.strip()
    if not text:
        return []

    sep_sentence = r"([。！？；.!?;])"
    raw_segments = re.split(sep_sentence, text)

    sentence_list = []
    buf = ""
    for seg in raw_segments:
        buf += seg
        if re.fullmatch(sep_sentence, seg):
            sentence_list.append(buf)
            buf = ""
    if buf.strip():
        sentence_list.append(buf)

    fine_sentences = []
    sub_split_pattern = r"([，、,])"
    for sent in sentence_list:
        if len(sent) <= chunk_size:
            fine_sentences.append(sent)
            continue
        sub_parts = re.split(sub_split_pattern, sent)
        sub_buf = ""
        for part in sub_parts:
            sub_buf += part
            if re.fullmatch(sub_split_pattern, part):
                fine_sentences.append(sub_buf)
                sub_buf = ""
        if sub_buf:
            fine_sentences.append(sub_buf)
    sentence_list = fine_sentences
    total_sents = len(sentence_list)

    chunks = []
    curr_start = 0

    while curr_start < total_sents:
        accumulate_len = 0
        end_idx = curr_start

        while end_idx < total_sents and accumulate_len + len(sentence_list[end_idx]) <= chunk_size:
            accumulate_len += len(sentence_list[end_idx])
            end_idx += 1

        if end_idx == curr_start:
            end_idx += 1

        block_text = "".join(sentence_list[curr_start:end_idx])

        while len(block_text) < min_chunk_size and end_idx < total_sents:
            block_text += sentence_list[end_idx]
            end_idx += 1

        chunks.append(block_text)

        block_total_len = len(block_text)
        cut_pos = max(0, block_total_len - overlap)
        walk_len = 0
        next_start = curr_start

        for i in range(curr_start, end_idx):
            sent_len = len(sentence_list[i])
            if walk_len >= cut_pos:
                break
            walk_len += sent_len
            next_start = i + 1

        if next_start == curr_start:
            next_start += 1
        curr_start = next_start

    return chunks


def _resolve_delimiter(delimiter: str) -> str:
    """将用户输入的快捷名或符号转为正则表达式。"""
    # 预设快捷名
    presets = {
        "\\n": r'\n', "\\n\\n": r'\n\s*\n', "\\t": r'\t',
    }
    if delimiter in presets:
        return presets[delimiter]
    # 如果看起来是正则（含反斜杠或括号等），直接使用
    if re.search(r'[\\\[\](){}.*+?^$|]', delimiter):
        return delimiter
    # 普通字面符号：转义后作为分隔符
    escaped = re.escape(delimiter)
    # 中文标点常见场景：分隔符前后可能有空格
    if re.search(r'[；;，,。、]', delimiter):
        return re.escape(delimiter) + r'\s*'
    return escaped
