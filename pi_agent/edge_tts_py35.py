#!/usr/bin/env python3
"""
Zero-dependency Python 3.5.2+ Microsoft Edge Neural TTS client (zh-HK Cantonese).
Ported cleanly from edge-tts v7.4.2 DRM v2 (CS64 + SHA-256) + stdlib TLS WebSocket.
Works directly on Kodansha ATOM's Raspberry Pi 3 (Python 3.5.2 / OpenSSL 1.0.2j).
"""

import base64
import binascii
import email.utils
import hashlib
import os
import socket
import ssl
import struct
import time
import uuid
from xml.sax.saxutils import escape

HOST = "speech.platform.bing.com"
PORT = 443
WS_PATH = "/consumer/speech/synthesize/readaloud/edge/v1"
TRUSTED_CLIENT_TOKEN = "6A5AA1D4EAFF4E9FB37E23D68491D6F4"
CHROMIUM_FULL_VERSION = "143.0.3650.75"
CHROMIUM_MAJOR_VERSION = "143"
SEC_MS_GEC_VERSION = "2-" + CHROMIUM_FULL_VERSION
WIN_EPOCH = 11644473600

_SHA256_INITIAL = (
    0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
    0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19,
)
_SHA256_STATE = (
    0xFD9FBEA2, 0x91243CE7, 0xBE499094, 0xCD2E1E0A,
    0x6C006F49, 0x04BD35AB, 0xFEB0A7E4, 0x03EFFBD2,
)
_SHA256_SCHEDULE = (
    0xEB24BF9E, 0x1558691F, 0xA0C09EE2, 0x0CFA32BA,
    0xA622EE8C, 0xD1DD9491, 0xC0DD25A0, 0xF9E70AB6,
    0xF0C31573, 0x7058CE4E, 0x7188E606, 0x00E5AB33,
    0xD258B060, 0x72766564,
)
_SHA256_ROUND_CONSTANTS = (
    0x428A2F98, 0x71374491, 0xB5C0FBCF, 0xE9B5DBA5,
    0x3956C25B, 0x59F111F1, 0x923F82A4, 0xAB1C5ED5,
    0xD807AA98, 0x12835B01, 0x243185BE, 0x550C7DC3,
    0x72BE5D74, 0x80DEB1FE, 0x9BDC06A7, 0xC19BF174,
    0xE49B69C1, 0xEFBE4786, 0x0FC19DC6, 0x240CA1CC,
    0x2DE92C6F, 0x4A7484AA, 0x5CB0A9DC, 0x76F988DA,
    0x983E5152, 0xA831C66D, 0xB00327C8, 0xBF597FC7,
    0xC6E00BF3, 0xD5A79147, 0x06CA6351, 0x14292967,
    0x27B70A85, 0x2E1B2138, 0x4D2C6DFC, 0x53380D13,
    0x650A7354, 0x766A0ABB, 0x81C2C92E, 0x92722C85,
    0xA2BFE8A1, 0xA81A664B, 0xC24B8B70, 0xC76C51A3,
    0xD192E819, 0xD6990624, 0xF40E3585, 0x106AA070,
    0x19A4C116, 0x1E376C08, 0x2748774C, 0x34B0BCB5,
    0x391C0CB3, 0x4ED8AA4A, 0x5B9CCA4F, 0x682E6FF3,
    0x748F82EE, 0x78A5636F, 0x84C87814, 0x8CC70208,
    0x90BEFFFA, 0xA4506CEB, 0xBEF9A3F7, 0xC67178F2,
)
_SHA256_ADJUSTMENT = 0xC9DC06A7
_SHA256_BLOCK_CONSTANTS = (
    _SHA256_ROUND_CONSTANTS[:14]
    + (_SHA256_ADJUSTMENT,)
    + _SHA256_ROUND_CONSTANTS[15:]
)
_SHA256_SIGMA0_ADJUSTMENT = 0x059C0B80
_SHA256_SIGMA1_ADJUSTMENT = 0x000B92C0

_CS64_COEFFICIENTS = (
    (0xE82E91B1, 0xB32700D0),
    (0x44DE24C6, 0x88DFF51D),
    (0x3BEB65BC, 0x29514038),
    (0xC89C5933, 0xB328CBDF),
    (0x8D1EC211, 0xD405B4D5),
    (0x314EF5D5, 0x26E55F3C),
    (0xE92491B1, 0x607801C6),
    (0xF0A5B9D5, 0x82B2C1FB),
    (0x06064CF3, 0xFA51A3DA),
    (0xDA79FA60, 0x207CC464),
    (0xBED20560, 0x3C3C74F3),
    (0x89F9C9F8, 0xD2D14B61),
    (0x35FA38C6, 0xBB04A2C1),
    (0xCB49E3C6, 0xC5626167),
)
_CS64_FACTOR = 0x82893933
_CS64_ADJUSTMENT0 = 0xF2F90B1A
_CS64_ADJUSTMENT1 = 0x0B1A0000
_U32_MASK = 0xFFFFFFFF

_clock_skew_seconds = 0.0


def _rol16(value):
    value &= _U32_MASK
    return ((value << 16) | (value >> 16)) & _U32_MASK


def _words_le4_even(data):
    padded = data + b"\x00" * ((-len(data)) % 4)
    if not padded:
        return []
    words = list(struct.unpack("<{0}I".format(len(padded) // 4), padded))
    if len(words) % 2:
        words.append(0)
    return words


def _sigma0(value):
    return ((value >> 7) ^ (value << 25) ^ (value >> 18) ^ (value << 14) ^ (value >> 3)) & _U32_MASK


def _sigma1(value):
    return ((value >> 17) ^ (value << 15) ^ (value >> 19) ^ (value << 13) ^ (value >> 10)) & _U32_MASK


def _expand_sha256_schedule(words, first_word=16):
    mask = _U32_MASK
    for index in range(first_word, 64):
        x = words[index - 2]
        y = words[index - 15]
        s1 = (x >> 17) ^ (x << 15) ^ (x >> 19) ^ (x << 13) ^ (x >> 10)
        s0 = (y >> 7) ^ (y << 25) ^ (y >> 18) ^ (y << 14) ^ (y >> 3)
        words.append((s1 + words[index - 7] + s0 + words[index - 16]) & mask)


def _sha256_rounds(state, words, first_round=0):
    a, b, c, d, e, f, g, h = state
    mask = _U32_MASK
    constants = _SHA256_BLOCK_CONSTANTS if first_round == 14 else _SHA256_ROUND_CONSTANTS
    for index in range(first_round, 64):
        rot_e = e * 0x100000001
        rot_a = a * 0x100000001
        t1 = (
            h
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (g ^ (e & (f ^ g)))
            + constants[index]
            + words[index]
        )
        t2 = ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22)) + ((a & b) | (c & (a | b)))
        a, b, c, d, e, f, g, h = (t1 + t2) & mask, a, b, c, (d + t1) & mask, e, f, g
    return a, b, c, d, e, f, g, h


def _sha256_init(data):
    mask = _U32_MASK
    words = [0] * 14 + [int.from_bytes(data[:3], "big"), int.from_bytes(data[3:7], "big")]
    for index in range(16, 30):
        value = _SHA256_SCHEDULE[index - 16]
        if index - 2 >= 14:
            value += (
                (_sigma1(words[index - 2]) ^ _SHA256_SIGMA1_ADJUSTMENT)
                if index == 16
                else _sigma1(words[index - 2])
            )
        if index - 7 >= 14:
            value += words[index - 7]
        if index - 15 >= 14:
            value += (
                (_sigma0(words[index - 15]) ^ _SHA256_SIGMA0_ADJUSTMENT)
                if index == 29
                else _sigma0(words[index - 15])
            )
        words.append(value & mask)
    words.append(
        (
            _sigma1(words[28])
            + words[23]
            + _sigma0(words[15])
            + words[14]
            + _SHA256_ADJUSTMENT
            - _SHA256_ROUND_CONSTANTS[14]
        )
        & mask
    )
    _expand_sha256_schedule(words, 31)
    working = _sha256_rounds(_SHA256_STATE, words, 14)
    return tuple((x + y) & mask for x, y in zip(_SHA256_INITIAL, working))


def _sha256_digest(data):
    mask = _U32_MASK
    length = 57 + len(data)
    padded = data[7:] + b"\x80" + b"\x00" * ((55 - length) % 64) + struct.pack(">Q", length * 8)
    state = _sha256_init(data[:7])
    for offset in range(0, len(padded), 64):
        words = list(struct.unpack(">16I", padded[offset : offset + 64]))
        _expand_sha256_schedule(words)
        working = _sha256_rounds(state, words)
        state = tuple((x + y) & mask for x, y in zip(state, working))
    return struct.pack(">8I", *state)


def _cs64_digest(data, digest):
    mask = _U32_MASK
    key_a, key_b = struct.unpack_from("<II", digest)
    key_a |= 1
    key_b |= 1
    factors = ((key_a * _CS64_FACTOR) & mask, (key_b * _CS64_FACTOR) & mask)
    terms = [
        (coeff * factors[idx % 2]) & mask
        for idx, (coeff, _) in enumerate(_CS64_COEFFICIENTS)
    ]
    offsets = [off for _, off in _CS64_COEFFICIENTS]
    for idx, word in enumerate(_words_le4_even(b"\x00" + data)):
        term = word * (key_a if idx % 2 == 0 else key_b)
        off = _rol16(word) * (0xEF0569FB if idx % 2 == 0 else 0xC31713DB)
        if idx == 0:
            term += _CS64_ADJUSTMENT0 * factors[0]
            off += _CS64_ADJUSTMENT1
        terms.append(term & mask)
        offsets.append(off & mask)

    swap_acc = swap_last = state = acc = 0
    for idx in range(0, len(terms), 2):
        x, y = terms[idx], terms[idx + 1]
        t = _rol16((offsets[idx] + x) & mask)
        q = (t * 0x76F50F34) & mask
        swap_acc += (_rol16(q) * 0xC3EFEA97 + q) & mask
        t = _rol16((offsets[idx + 1] + y) & mask)
        q = (t * 0x1881CE3C) & mask
        swap_last = (_rol16(q) * 0x35BD1EC9 + q) & mask
        swap_acc = (swap_acc + swap_last) & mask

        state = (state * key_a + x) & mask
        state = (_rol16(state) * 0xCF98B111) & mask
        state = (_rol16(state) * 0x87085B9F) & mask
        state = (_rol16(state) * 0x12CEB96D) & mask
        state = (_rol16(state) * 0x257E1D83) & mask
        acc += state
        t = (state * key_b + y) & mask
        t = (_rol16(t) * 0xA27416F5) & mask
        t = (_rol16(t) * 0xD38396FF) & mask
        state = (_rol16((_rol16(t) * 0x7C932B89) & mask) * 0xBFA49F69) & mask
        acc = (acc + state) & mask
    return swap_last ^ state, swap_acc ^ acc


def generate_sec_ms_gec():
    ticks = time.time() + _clock_skew_seconds
    ticks += WIN_EPOCH
    ticks -= ticks % 300
    ticks *= 1e9 / 100.0
    raw = "{0:.0f}{1}".format(ticks, TRUSTED_CLIENT_TOKEN).encode("ascii")
    digest = _sha256_digest(raw)
    cs64_bytes = struct.pack("<II", *_cs64_digest(raw, digest))
    cs64_hex = binascii.hexlify(cs64_bytes).decode("ascii").upper()
    sha_hex = binascii.hexlify(digest).decode("ascii").upper()
    return "{0}-{1}".format(cs64_hex, sha_hex)


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("Socket closed early")
        buf.extend(chunk)
    return bytes(buf)


def _ws_send(sock, opcode, payload):
    mask_key = os.urandom(4)
    length = len(payload)
    header = bytearray()
    header.append(0x80 | (opcode & 0x0F))
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
    sock.sendall(bytes(header) + masked)


def _ws_recv(sock):
    full_payload = bytearray()
    msg_opcode = None
    while True:
        hdr = _recv_exact(sock, 2)
        b1, b2 = hdr[0], hdr[1]
        fin = (b1 & 0x80) != 0
        opcode = b1 & 0x0F
        masked = (b2 & 0x80) != 0
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", _recv_exact(sock, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
        mask_key = _recv_exact(sock, 4) if masked else None
        data = _recv_exact(sock, length) if length > 0 else b""
        if mask_key is not None:
            data = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))

        if opcode == 0x9:  # PING -> PONG
            _ws_send(sock, 0xA, data)
            continue
        if opcode == 0xA:  # PONG
            continue
        if opcode == 0x8:  # CLOSE
            return 0x8, data

        if msg_opcode is None:
            msg_opcode = opcode
        full_payload.extend(data)
        if fin:
            return msg_opcode, bytes(full_payload)


def _date_to_string():
    return time.strftime(
        "%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)",
        time.gmtime(),
    )


def _adjust_skew_from_headers(header_text):
    global _clock_skew_seconds
    for line in header_text.split("\r\n"):
        if line.lower().startswith("date:"):
            val = line.split(":", 1)[1].strip()
            try:
                dt = email.utils.parsedate_to_datetime(val)
                server_ts = dt.timestamp()
                _clock_skew_seconds += server_ts - (time.time() + _clock_skew_seconds)
                return True
            except Exception:
                return False
    return False


def synthesize_mp3(text, voice="zh-HK-HiuGaaiNeural", pitch="+22Hz", rate="+6%", volume="+0%", timeout=15):
    """Synthesizes Hong Kong Cantonese text to MP3 bytes via Microsoft Edge Neural TTS."""
    clean = (text or "").strip()
    if not clean:
        return b""

    last_err = None
    for attempt in range(2):
        sock = None
        try:
            cafile = "/etc/ssl/certs/ca-certificates.crt"
            if os.path.exists(cafile):
                ctx = ssl.create_default_context(cafile=cafile)
            else:
                ctx = ssl.create_default_context()

            raw_sock = socket.create_connection((HOST, PORT), timeout=timeout)
            sock = ctx.wrap_socket(raw_sock, server_hostname=HOST)
            sock.settimeout(timeout)

            conn_id = uuid.uuid4().hex
            gec = generate_sec_ms_gec()
            muid = binascii.hexlify(os.urandom(16)).decode("ascii").upper()
            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")

            req_path = "{0}?TrustedClientToken={1}&ConnectionId={2}&Sec-MS-GEC={3}&Sec-MS-GEC-Version={4}".format(
                WS_PATH, TRUSTED_CLIENT_TOKEN, conn_id, gec, SEC_MS_GEC_VERSION
            )
            ua = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/{0}.0.0.0 Safari/537.36 Edg/{0}.0.0.0"
            ).format(CHROMIUM_MAJOR_VERSION)

            handshake = (
                "GET {0} HTTP/1.1\r\n"
                "Host: {1}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Key: {2}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "Pragma: no-cache\r\n"
                "Cache-Control: no-cache\r\n"
                "Origin: chrome-extension://jdiccldimpdaibmpdkjnbmckianbfold\r\n"
                "User-Agent: {3}\r\n"
                "Accept-Language: en-US,en;q=0.9\r\n"
                "Cookie: muid={4};\r\n\r\n"
            ).format(req_path, HOST, ws_key, ua, muid)
            sock.sendall(handshake.encode("ascii"))

            resp_buf = bytearray()
            while b"\r\n\r\n" not in resp_buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise RuntimeError("Closed during WS handshake")
                resp_buf.extend(chunk)
            header_part = bytes(resp_buf[: resp_buf.index(b"\r\n\r\n")]).decode("latin-1", "replace")
            status_line = header_part.split("\r\n", 1)[0]
            if "101" not in status_line:
                if "403" in status_line and attempt == 0 and _adjust_skew_from_headers(header_part):
                    continue
                raise RuntimeError("Edge-TTS handshake failed: " + status_line)

            # 1) Send speech.config
            cfg_msg = (
                "X-Timestamp:{0}\r\n"
                "Content-Type:application/json; charset=utf-8\r\n"
                "Path:speech.config\r\n\r\n"
                '{{"context":{{"synthesis":{{"audio":{{"metadataoptions":{{'
                '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"}},'
                '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}}}}}\r\n'
            ).format(_date_to_string())
            _ws_send(sock, 0x1, cfg_msg.encode("utf-8"))

            # 2) Send SSML
            ssml = (
                "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='zh-HK'>"
                "<voice name='{0}'>"
                "<prosody pitch='{1}' rate='{2}' volume='{3}'>{4}</prosody>"
                "</voice></speak>"
            ).format(voice, pitch, rate, volume, escape(clean))
            ssml_msg = (
                "X-RequestId:{0}\r\n"
                "Content-Type:application/ssml+xml\r\n"
                "X-Timestamp:{1}Z\r\n"
                "Path:ssml\r\n\r\n"
                "{2}"
            ).format(uuid.uuid4().hex, _date_to_string(), ssml)
            _ws_send(sock, 0x1, ssml_msg.encode("utf-8"))

            # 3) Collect MP3 chunks until turn.end
            mp3_chunks = []
            while True:
                opcode, payload = _ws_recv(sock)
                if opcode == 0x8:
                    break
                if opcode == 0x1:
                    if b"Path:turn.end" in payload:
                        break
                elif opcode == 0x2 and len(payload) >= 2:
                    hdr_len = struct.unpack("!H", payload[:2])[0]
                    hdr = payload[2 : 2 + hdr_len]
                    body = payload[2 + hdr_len :]
                    if b"Path:audio" in hdr and len(body) > 0:
                        mp3_chunks.append(body)

            out = b"".join(mp3_chunks)
            if not out:
                raise RuntimeError("No audio bytes received from Edge-TTS")
            return out
        except Exception as exc:
            last_err = exc
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    raise RuntimeError("Edge-TTS failed: " + str(last_err))


if __name__ == "__main__":
    import sys
    sample = sys.argv[1] if len(sys.argv) > 1 else "哈囉！我係小飛俠，而家全機獨立運行緊廣東話系統啦！"
    t0 = time.time()
    mp3 = synthesize_mp3(sample)
    print("OK bytes={0} elapsed={1:.2f}s".format(len(mp3), time.time() - t0))
    if len(sys.argv) > 2:
        with open(sys.argv[2], "wb") as f:
            f.write(mp3)
