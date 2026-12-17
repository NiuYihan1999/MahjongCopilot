// ==UserScript==
// @name         MahjongCopilot · 雀魂牌谱下载
// @namespace    https://github.com/NiuYihan1999/MahjongCopilot
// @version      0.7.5
// @description  打开雀魂回放后点击右上角「牌谱」或按 S，导出天凤格式 JSON。仅在本地转换。
// @license      MIT
// @match        https://game.maj-soul.com/*
// @match        https://game.majsoul.com/*
// @match        https://game.mahjongsoul.com/*
// @match        https://mahjongsoul.game.yo-star.com/*
// @match        https://majsoul.union-game.com/0/*
// @run-at       document-start
// @noframes
// @sandbox      raw
// @grant        none
// ==/UserScript==

(() => {
  "use strict";
  const gameHosts = ["game.maj-soul.com", "game.majsoul.com", "game.mahjongsoul.com",
    "mahjongsoul.game.yo-star.com", "majsoul.union-game.com"];
  if (window !== top || location.protocol !== "https:" || !gameHosts.includes(location.host) ||
      (location.host === "majsoul.union-game.com" && !location.pathname.startsWith("/0/"))) return;
  const host = null; // COPILOT_REPLAY_HOST
  const installed = Symbol.for("MahjongCopilot.replay.v1");
  const panelInstalled = Symbol.for("MahjongCopilot.replay.panel.v1");
  if (window[panelInstalled]) {
    if (host) window[panelInstalled](host);
    return;
  }
  const legacy = !!window[installed]; // 0.7.4 has a non-configurable boolean marker.
  let bridge = host;

  /*
   * Offline conversion adapted from AsaChiri/majsoul-naga, source:
   * https://github.com/AsaChiri/majsoul-naga/tree/75d815e41855149823d985be86359233a64d869b
   * Modified for strict wire/round checks, three-player games and rule settings.
   * MIT License
   *
   * Copyright (c) 2026 AsaChiri
   *
   * Permission is hereby granted, free of charge, to any person obtaining a copy
   * of this software and associated documentation files (the "Software"), to deal
   * in the Software without restriction, including without limitation the rights
   * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
   * copies of the Software, and to permit persons to whom the Software is
   * furnished to do so, subject to the following conditions:
   *
   * The above copyright notice and this permission notice shall be included in all
   * copies or substantial portions of the Software.
   *
   * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
   * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
   * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
   * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
   * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
   * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
   * SOFTWARE.
   */

  // ---- generic protobuf wire decoder ------------------------------------
  // decode(Uint8Array) -> { fieldNumber: [values] }, value = number (varint) or Uint8Array (len-delimited)
  // varints are read as BigInt for exactness; negative int32/64 are sign-extended
  // to a full 64-bit varint, so values are interpreted as signed.
  function checkRecord(ok, reason = "牌谱数据损坏或不完整") {
    if (!ok) throw new Error(reason);
  }
  function num(b) {
    checkRecord(typeof b === "bigint");
    const value = Number(BigInt.asIntN(64, b));
    checkRecord(Number.isSafeInteger(value));
    return value;
  }
  function readVarint(buf, p) {
    let result = 0n;
    for (let shift = 0n; ; shift += 7n) {
      const b = buf[p.i++];
      checkRecord(b !== undefined && (shift < 63n || b <= 1));
      result |= BigInt(b & 0x7f) << shift;
      if (!(b & 0x80)) return result;
    }
  }
  function decode(buf) {
    checkRecord(buf instanceof Uint8Array);
    const out = Object.create(null), p = { i: 0 };
    while (p.i < buf.length) {
      const tag = Number(readVarint(buf, p));
      checkRecord(tag >= 8 && tag <= 0xffffffff);
      const fn = tag >>> 3, wt = tag & 7;
      let val;
      if (wt === 0) {
        val = readVarint(buf, p);
      } else {
        checkRecord(wt === 2 || wt === 1 || wt === 5);
        const len = wt === 2 ? Number(readVarint(buf, p)) : wt === 1 ? 8 : 4;
        checkRecord(len <= buf.length - p.i);
        if (wt === 2) val = buf.subarray(p.i, p.i + len);
        p.i += len;
        if (wt !== 2) continue; // no fixed32/64 fields needed by the converter
      }
      (out[fn] = out[fn] || []).push(val);
    }
    return out;
  }
  const TD = new TextDecoder("utf-8", { fatal: true });
  const one = (m, n) => m[n] ? m[n][0] : undefined;
  const all = (m, n) => m[n] || [];
  const pint = (m, n) => num(one(m, n) ?? 0n);
  const pbool = (m, n) => pint(m, n) !== 0;
  const pstr = (m, n) => m[n] ? TD.decode(one(m, n)) : "";
  const pstrs = (m, n) => all(m, n).map(v => TD.decode(v));
  const psub = (m, n) => m[n] ? decode(one(m, n)) : null;
  const psubs = (m, n) => all(m, n).map(decode);
  function pints(m, n) {
    // packed-or-unpacked repeated varints (signed)
    const out = [];
    for (const v of all(m, n)) {
      if (v instanceof Uint8Array) {
        const p = { i: 0 };
        while (p.i < v.length) out.push(num(readVarint(v, p)));
      } else out.push(num(v));
    }
    return out;
  }

  // ---- tiles -------------------------------------------------------------
  const TSUMOGIRI = 60;
  const TYPE = { m: 0, p: 1, s: 2, z: 3 };
  function tile(text) {
    checkRecord(/^[0-9][mpsz]$/i.test(text), "牌谱中的牌值无效");
    return { num: parseInt(text[0], 10), t: TYPE[text[1].toLowerCase()] };
  }
  function tEnc(x) {
    return x.num !== 0 ? 10 * (x.t + 1) + x.num : 50 + (x.t + 1);
  }
  function tDeaka(x) {
    return x.num === 0 && x.t !== TYPE.z ? { num: 5, t: x.t } : x;
  }
  const tEq = (a, b) => a.num === b.num && a.t === b.t;

  // ---- meld / discard encoders (return int or string) -------------------
  function encDiscard(s) {
    let v = s.tsumogiri ? TSUMOGIRI : tEnc(s.tile);
    return s.riichi ? "r" + v : v;
  }
  function encChi(s) {
    return "c" + tEnc(s.called) + tEnc(s.a) + tEnc(s.b);
  }
  function encPon(s) {
    const t = [String(tEnc(s.a)), String(tEnc(s.b))];
    t.splice(s.fr, 0, "p" + tEnc(s.called));
    return t.join("");
  }
  function encDaiminkan(s) {
    let pos = s.fr === 2 ? 3 : s.fr;
    const t = [String(tEnc(s.a)), String(tEnc(s.b)), String(tEnc(s.c))];
    t.splice(pos, 0, "m" + tEnc(s.called));
    return t.join("");
  }
  function encAnkan(s) {
    const t = tEnc(s.tile);
    if (s.tile.num === 5 && s.tile.t !== TYPE.z && s.red) {
      const red = tEnc({ num: 0, t: s.tile.t });
      return "" + red + (s.red === 2 ? red : t) + t + "a" + t;
    }
    return "" + t + t + t + "a" + t;
  }
  function encKakan(s) {
    return encPon(s.pon).replace("p", "k" + tEnc(s.added));
  }
  const encZero = () => 0;
  const encNorth = () => "f44";
  function encStream(item) {
    if (item.kind === "tile") return tEnc(item);
    return item.enc(item);
  }

  // ---- scoring constants & yaku -----------------------------------------
  const DAISANGEN = 37,
    DAISUUSHI = 50;
  const TSUMO_OYA_PAYS_KO = 16000,
    TSUMO_KO_PAYS_OYA = 16000,
    TSUMO_KO_PAYS_KO = 8000,
    RON_OYA = 48000,
    RON_KO = 32000;
  const WINDS = ["東", "南", "西", "北"];
  const LIMIT = {
    mangan: "満貫",
    haneman: "跳満",
    baiman: "倍満",
    sanbaiman: "三倍満",
    yakuman: "役満",
    kazoe: "数え役満",
  };
  const ABORT = { 1: "九種九牌", 2: "四風連打", 3: "四家立直", 4: "四開槓", 5: "三家和" };
  const YAKU_NAMES = {
    1: "門前清自摸和",
    2: "立直",
    3: "槍槓",
    4: "嶺上開花",
    5: "海底摸月",
    6: "河底撈魚",
    7: "役牌 白",
    8: "役牌 發",
    9: "役牌 中",
    10: "役牌:自風牌",
    11: "役牌:場風牌",
    12: "断幺九",
    13: "一盃口",
    14: "平和",
    15: "混全帯幺九",
    16: "一気通貫",
    17: "三色同順",
    18: "ダブル立直",
    19: "三色同刻",
    20: "三槓子",
    21: "対々和",
    22: "三暗刻",
    23: "小三元",
    24: "混老頭",
    25: "七対子",
    26: "純全帯幺九",
    27: "混一色",
    28: "二盃口",
    29: "清一色",
    30: "一発",
    31: "ドラ",
    32: "赤ドラ",
    33: "裏ドラ",
    34: "抜きドラ",
    35: "天和",
    36: "地和",
    37: "大三元",
    38: "四暗刻",
    39: "字一色",
    40: "緑一色",
    41: "清老頭",
    42: "国士無双",
    43: "小四喜",
    44: "四槓子",
    45: "九蓮宝燈",
    46: "八連荘",
    47: "純正九蓮宝燈",
    48: "四暗刻単騎",
    49: "国士無双１３面",
    50: "大四喜",
    51: "燕返し",
    52: "槓振り",
    53: "十二落抬",
    54: "五門斉",
    55: "三連刻",
    56: "一色三順",
    57: "一筒摸月",
    58: "九筒撈魚",
    59: "人和",
    60: "大車輪",
    61: "大竹林",
    62: "大数隣",
    63: "石の上にも三年",
    64: "大七星",
    1000: "根",
    1001: "嶺上開花",
    1002: "嶺上放銃",
    1003: "無番和",
    1004: "槍槓",
    1005: "対々和",
    1006: "清一色",
    1007: "七対子",
    1008: "帯幺九",
    1009: "金勾釣",
    1010: "清対",
    1011: "将対",
    1012: "龍七対",
    1013: "清七対",
    1014: "清金勾釣",
    1015: "清龍七対",
    1016: "十八羅漢",
    1017: "清十八羅漢",
    1018: "天和",
    1019: "地和",
    1020: "清幺九",
    1021: "海底摸月",
  };

  function yakuName(id, rnd, seat) {
    if (id === 10) return "自風 " + WINDS[(seat - (rnd.kyoku % 4) + rnd.players) % rnd.players];
    if (id === 11) return "場風 " + WINDS[Math.floor(rnd.kyoku / 4)];
    if (id === 18) return "両立直";
    return YAKU_NAMES[id] || "yaku" + id;
  }
  function pointLevel(pt) {
    let j;
    if (pt.ron === 0) j = pt.oya ? (pt.tsumo * 3) / 1.5 : pt.tsumo * 2 + pt.tsumo_oya;
    else j = pt.oya ? pt.ron / 1.5 : pt.ron;
    if (j >= 32000) return "yakuman";
    if (j >= 24000) return "sanbaiman";
    if (j >= 16000) return "baiman";
    if (j >= 12000) return "haneman";
    if (j >= 8000) return "mangan";
    return null;
  }
  function scoreString(w) {
    let pts;
    if (w.tsumo) {
      const child = w.point.tsumo + w.point.extra;
      pts = w.oya ? `${child}点∀` : `${child}-${w.point.tsumo_oya + w.point.extra}点`;
    }
    else pts = `${w.point.ron}点`;
    const fuhan = `${w.fu}符${w.han}飜${pts}`;
    const lv = pointLevel(w.point);
    if (lv === null) return fuhan;
    if (lv === "yakuman") return (w.han >= 13 ? LIMIT.kazoe : LIMIT.yakuman) + pts;
    if (lv === "mangan") {
      const tm = w.han >= 5 || (w.han >= 4 && w.fu >= 40) || (w.han >= 3 && w.fu >= 70);
      return tm ? LIMIT.mangan + pts : fuhan;
    }
    return LIMIT[lv] + pts;
  }

  // ---- game parser (port of records.py) ---------------------------------
  const rel = (seat, feeder) => (seat - feeder + 3) % 4;
  function GameParser(meta) {
    this.meta = meta;
    this.players = meta.playerCount;
    this.kyokus = [];
    this.cur = null;
  }
  GameParser.prototype.feed = function (name, m) {
    if (name !== "RecordNewRound") checkRecord(this.cur, "牌谱缺少开局记录");
    switch (name) {
      case "RecordNewRound":
        return this._newRound(m);
      case "RecordDealTile":
        return this._deal(m);
      case "RecordDiscardTile":
        return this._discard(m);
      case "RecordChiPengGang":
        return this._call(m);
      case "RecordAnGangAddGang":
        return this._kan(m);
      case "RecordBaBei":
        checkRecord(this.players === 3, "四人牌谱含拔北记录");
        this.ldseat = this._seat(m);
        this.cur.discards[this.ldseat].push({ enc: encNorth });
        this._dora(pstrs(m, 6));
        return;
      case "RecordLiuJu":
        return this._liuju(m);
      case "RecordNoTile":
        return this._notile(m);
      case "RecordHule":
        return this._hule(m);
      default:
        throw new Error("不支持的牌谱动作 " + name.slice(0, 48));
    }
  };
  GameParser.prototype._seat = function (m, field = 1) {
    const seat = pint(m, field);
    checkRecord(seat >= 0 && seat < this.players, "牌谱中的座位无效");
    return seat;
  };
  GameParser.prototype._acceptRiichi = function () {
    if (this._pending) {
      this._pending = false;
      this.nriichi++;
    }
  };
  GameParser.prototype._dora = function (doras) {
    if (doras.length > this.cur.doras.length) this.cur.doras = doras.map(tile);
  };
  GameParser.prototype._countPao = function (t, owner, feeder) {
    if (t.t !== TYPE.z) return;
    if (t.num >= 1 && t.num <= 4) {
      if (++this.nowinds[owner] === 4) this.paowind = feeder;
    } else if (t.num >= 5 && t.num <= 7) {
      if (++this.nodrags[owner] === 3) this.paodrag = feeder;
    }
  };
  GameParser.prototype._newRound = function (m) {
    const scores = pints(m, 5);
    checkRecord(!this.cur, "上一局没有结束记录");
    checkRecord(scores.length === 3 || scores.length === 4, "仅支持三人和四人牌谱");
    if (this.players) checkRecord(scores.length === this.players, "牌谱人数不一致");
    this.players = scores.length;
    if (this.players === 3) scores.push(0);
    this.dealer = this._seat(m, 2);
    checkRecord(pint(m, 1) >= 0 && pint(m, 1) < 4);
    const dora = pstr(m, 4);
    const doras = dora ? [tile(dora)] : pstrs(m, 16).map(tile);
    const haipais = [7, 8, 9, 10].map((n) => pstrs(m, n).map(tile));
    checkRecord(doras.length > 0 && doras.length <= 5, "宝牌指示牌无效");
    for (let seat = 0; seat < 4; seat++) {
      const count = seat >= this.players ? 0 : seat === this.dealer ? 14 : 13;
      checkRecord(haipais[seat].length === count, "配牌数据不完整");
    }
    this.cur = {
      rnd: { players: this.players, kyoku: 4 * pint(m, 1) + pint(m, 2), honba: pint(m, 3), riichi: pint(m, 6) },
      init: scores,
      doras,
      draws: [[], [], [], []],
      discards: [[], [], [], []],
      haipais,
      result: null,
    };
    this.popped = this.cur.haipais[this.dealer].pop();
    this.cur.draws[this.dealer].push({ kind: "tile", ...this.popped });
    this.ldseat = -1;
    this.nriichi = 0;
    this.nkan = 0;
    this._pending = false;
    this.nowinds = [0, 0, 0, 0];
    this.nodrags = [0, 0, 0, 0];
    this.paowind = -1;
    this.paodrag = -1;
  };
  GameParser.prototype._deal = function (m) {
    this._acceptRiichi();
    this._dora(pstrs(m, 6));
    this.cur.draws[this._seat(m)].push({ kind: "tile", ...tile(pstr(m, 2)) });
  };
  GameParser.prototype._discard = function (m) {
    const seat = this._seat(m),
      t = tile(pstr(m, 2));
    let tg = pbool(m, 5);
    if (seat === this.dealer && this.cur.discards[seat].length === 0 && this.popped && tEq(t, this.popped))
      tg = true;
    const riichi = pbool(m, 3);
    this.cur.discards[seat].push({ enc: encDiscard, tile: t, tsumogiri: tg, riichi });
    if (riichi) this._pending = true;
    this.ldseat = seat;
    this._dora(pstrs(m, 8));
  };
  GameParser.prototype._call = function (m) {
    this._acceptRiichi();
    const seat = this._seat(m),
      type = pint(m, 2),
      tiles = pstrs(m, 3).map(tile);
    checkRecord(this.ldseat >= 0 && this.ldseat !== seat && tiles.length === (type === 2 ? 4 : 3), "副露数据不完整");
    if (type === 0) this.cur.draws[seat].push({ enc: encChi, a: tiles[0], b: tiles[1], called: tiles[2] });
    else if (type === 1) {
      const fr = rel(seat, this.ldseat);
      this._countPao(tiles[0], seat, this.ldseat);
      this.cur.draws[seat].push({ enc: encPon, a: tiles[0], b: tiles[1], called: tiles[2], fr });
    } else if (type === 2) {
      const fr = rel(seat, this.ldseat);
      this._countPao(tiles[0], seat, this.ldseat);
      this.cur.draws[seat].push({
        enc: encDaiminkan,
        a: tiles[0],
        b: tiles[1],
        c: tiles[2],
        called: tiles[3],
        fr,
      });
      this.cur.discards[seat].push({ enc: encZero });
      this.nkan++;
    } else throw new Error("bad RecordChiPengGang.type=" + type);
  };
  GameParser.prototype._kan = function (m) {
    const seat = this._seat(m),
      type = pint(m, 2),
      t = tile(pstr(m, 3));
    this.ldseat = seat;
    this._dora(pstrs(m, 6));
    if (type === 3) {
      this._countPao(t, seat, -1);
      const red = this.meta.redCount === 0 ? 0 : this.meta.redCount === 4 && t.t === TYPE.p ? 2 : 1;
      this.cur.discards[seat].push({ enc: encAnkan, tile: tDeaka(t), red });
      this.nkan++;
    } else if (type === 2) {
      for (const s of this.cur.draws[seat]) {
        if (s.enc === encPon && tEq(tDeaka(s.called), tDeaka(t))) {
          this.cur.discards[seat].push({ enc: encKakan, pon: s, added: t });
          this.nkan++;
          return;
        }
      }
      throw new Error("牌谱中加杠前缺少碰牌");
    } else throw new Error("杠牌类型无效");
  };
  GameParser.prototype._finish = function () {
    this.kyokus.push(this.cur);
    this.cur = null;
  };
  GameParser.prototype._liuju = function (m) {
    this._acceptRiichi();
    const type = pint(m, 1);
    let r;
    if (type === 1) r = 1;
    else if (type === 2) r = 2;
    else if (this.nriichi === 4) r = 3;
    else if (this.nkan >= 4) r = 4;
    else if (type === 5) r = 5;
    else throw new Error("bad RecordLiuJu.type=" + type);
    this.cur.result = { kind: "abort", code: r };
    this._finish();
  };
  GameParser.prototype._notile = function (m) {
    const delta = [0, 0, 0, 0];
    for (const s of psubs(m, 3)) {
      const d = pints(s, 3);
      checkRecord(!d.length || d.length === this.players);
      d.forEach((x, i) => (delta[i] += x));
    }
    this.cur.result = { kind: "ryuukyoku", delta, nagashi: pbool(m, 1) };
    this._finish();
  };
  GameParser.prototype._hule = function (m) {
    const wins = [];
    this._dora(pstrs(m, 7));
    let ura = [];
    for (const h of psubs(m, 1)) {
      const li = pstrs(h, 9);
      if (li.length > ura.length) ura = li.map(tile);
      wins.push(this._parseHule(h));
    }
    checkRecord(wins.length > 0 && wins.length < this.players &&
      new Set(wins.map(w => w.seat)).size === wins.length, "和牌记录不完整");
    // Single winner: prefer the recorded payment (including responsibility
    // payments) if the stick balance matches Tenhou's separate riichi markers.
    const paid = pints(m, 3);
    if (paid.length) {
      checkRecord(paid.length === this.players);
      const sum = a => a.reduce((total, x) => total + x, 0);
      if (wins.length === 1 && sum(paid) === sum(wins[0].delta)) {
        wins[0].delta = this.players === 3 ? [...paid, 0] : paid;
      }
    }
    this.cur.result = { kind: "agari", wins, ura, rnd: this.cur.rnd };
    this._finish();
  };
  GameParser.prototype._parseHule = function (h) {
    const rp = this.nriichi === -1 ? 0 : 1000 * (this.nriichi + this.cur.rnd.riichi);
    const hb = 100 * this.cur.rnd.honba;
    const seat = this._seat(h, 4),
      zimo = pbool(h, 5),
      qinjia = seat === this.dealer,
      yiman = pbool(h, 10);
    const count = pint(h, 11),
      fu = pint(h, 13);
    const rong = pint(h, 15),
      zqin = pint(h, 16),
      zxian = pint(h, 17);
    const fans = psubs(h, 12).map((f) => ({ id: pint(f, 3), val: pint(f, 2) }));

    // pao
    let pao = false,
      liable = -1,
      liableFor = 0;
    if (yiman)
      for (const f of fans) {
        if (f.id === DAISUUSHI && this.paowind !== -1) {
          pao = true;
          liable = this.paowind;
          liableFor = f.val;
          break;
        }
        if (f.id === DAISANGEN && this.paodrag !== -1) {
          pao = true;
          liable = this.paodrag;
          liableFor = f.val;
          break;
        }
      }

    const delta = [0, 0, 0, 0];
    const honba = (this.players - 1) * hb;
    let point;
    if (zimo) {
      checkRecord(zxian > 0 && (qinjia || zqin > 0), "自摸点数不完整");
      // In sanma without tsumo loss, each payer also pays half of the
      // missing player's share rounded up to the nearest hundred.
      const extra = this.players === 3 && this.meta.tsumoLossOff ? Math.ceil(zxian / 200) * 100 : 0;
      delta[seat] = rp;
      for (let i = 0; i < this.players; i++) {
        if (i === seat) continue;
        delta[i] = -hb - extra - (i === this.dealer ? zqin : zxian);
        delta[seat] -= delta[i];
      }
      point = { tsumo: zxian, tsumo_oya: qinjia ? 0 : zqin, ron: 0, oya: qinjia, extra };
    } else {
      checkRecord(this.ldseat >= 0 && this.ldseat !== seat && rong > 0, "荣和记录不完整");
      delta[seat] = rp + honba + rong;
      delta[this.ldseat] = -honba - rong;
      point = { ron: rong, tsumo: 0, tsumo_oya: 0, oya: qinjia };
      this.nriichi = -1;
    }
    if (pao && !zimo) {
      const pay = honba + liableFor * (qinjia ? RON_OYA : RON_KO) / 2;
      delta[liable] -= pay;
      delta[this.ldseat] += pay;
    } else if (pao) {
      const base = qinjia ? TSUMO_OYA_PAYS_KO : TSUMO_KO_PAYS_KO;
      const extra = this.players === 3 && this.meta.tsumoLossOff ? base / 2 : 0;
      for (let i = 0; i < this.players; i++) {
        if (i === seat || i === liable) continue;
        const pay = hb + liableFor * ((i === this.dealer ? TSUMO_KO_PAYS_OYA : base) + extra);
        delta[i] += pay;
        delta[liable] -= pay;
      }
      if (this.players === 3 && !extra) {
        delta[liable] -= liableFor * base;
        delta[seat] += liableFor * base;
      }
    }
    return {
      seat,
      from: zimo ? seat : this.ldseat,
      pao: pao ? liable : seat,
      han: count,
      fu,
      yaku: fans,
      oya: qinjia,
      tsumo: zimo,
      yakuman: yiman,
      point,
      delta,
    };
  };

  // ---- result + round encoders (port of model.py/scoring.py) ------------
  function dumpResult(r) {
    if (r.kind === "abort") return [ABORT[r.code]];
    if (r.kind === "ryuukyoku") return [r.nagashi ? "流し満貫" : "流局", r.delta];
    const out = ["和了"];
    for (const w of r.wins) {
      out.push(w.delta);
      const detail = [w.seat, w.from, w.pao, scoreString(w)];
      for (const y of w.yaku)
        detail.push(`${yakuName(y.id, r.rnd, w.seat)}(${w.yakuman ? "役満" : y.val + "飜"})`);
      out.push(detail);
    }
    return out;
  }
  function dumpKyoku(k) {
    const entry = [
      [k.rnd.kyoku, k.rnd.honba, k.rnd.riichi],
      k.init,
      k.doras.map(tEnc),
      k.result && k.result.kind === "agari" ? k.result.ura.map(tEnc) : [],
    ];
    for (let seat = 0; seat < 4; seat++) {
      entry.push(k.haipais[seat].map(tEnc));
      entry.push(k.draws[seat].map(encStream));
      entry.push(k.discards[seat].map(encStream));
    }
    if (k.result) entry.push(dumpResult(k.result));
    return entry;
  }

  // ---- ResGameRecord -> tenhou.net/6 ------------------------------------
  // Split decode (header + data/data_url) from convert, so large replays that
  // return a `data_url` instead of inline `data` can be fetched asynchronously.
  function decodeRecord(resBytes) {
    const res = decode(resBytes);
    const err = psub(res, 1);
    if (err && pint(err, 1)) throw new Error("fetch_game_record error " + pint(err, 1));
    const head = psub(res, 3);
    checkRecord(head && pstr(head, 1), "缺少牌谱编号");
    const data = one(res, 4), dataUrl = pstr(res, 5);
    checkRecord((!data || data instanceof Uint8Array) && (data?.length || dataUrl), "牌谱内容为空");
    const cfg = psub(head, 5); // RecordGame.config -> GameConfig
    const gmode = cfg ? psub(cfg, 2) : null; // GameConfig.mode -> GameMode
    const mode = gmode ? pint(gmode, 1) : 0; // GameMode.mode: 1=East(tonpuu), 2=South(hanchan)

    const settings = gmode && psub(gmode, 6);
    const room = cfg && psub(cfg, 3);
    const custom = settings && room && !pint(room, 2) && (pint(room, 1) || pint(room, 3));

    // names from RecordGame.accounts (AccountInfo: seat=2, nickname=3)
    const names = ["AI", "AI", "AI", "AI"];
    for (const a of psubs(head, 11)) {
      const seat = pint(a, 2),
        nick = pstr(a, 3);
      if (seat >= 0 && seat < 4 && nick) names[seat] = nick;
    }
    // final scores from RecordGame.result.players (PlayerItem: seat=1, total_point=2, part_point_1=3)
    const sc = [0, 0, 0, 0, 0, 0, 0, 0];
    const result = psub(head, 12);
    const players = result ? psubs(result, 1) : [];
    const seats = new Set();
    for (const p of players) {
      const seat = pint(p, 1);
      checkRecord(seat >= 0 && seat < players.length && !seats.has(seat), "结算座位无效");
      seats.add(seat);
      sc[2 * seat] = pint(p, 3);
      sc[2 * seat + 1] = pint(p, 2) / 1000;
    }
    checkRecord(!players.length || players.length === 3 || players.length === 4, "结算人数无效");
    return {
      uuid: pstr(head, 1),
      endTime: pint(head, 3),
      data,
      dataUrl,
      playerCount: players.length,
      redCount: custom ? pint(settings, 3) : undefined,
      tsumoLossOff: !!custom && !pbool(settings, 39),
      mode,
      names,
      sc,
    };
  }
  function convert(dataBlob, meta) {
    const inner = decode(dataBlob);
    checkRecord(pstr(inner, 1) === ".lq.GameDetailRecords", "不是雀魂牌谱数据");
    const details = decode(one(inner, 2));
    // GameAction also carries user inputs and events without a result.
    const blobs = details[1] && (pint(details, 2) < 210715 || !details[3])
      ? all(details, 1)
      : psubs(details, 3).map(a => one(a, 3)).filter(b => b && b.length);

    const parser = new GameParser(meta);
    for (const blob of blobs) {
      const w = decode(blob);
      const name = pstr(w, 1).replace(/^\.lq\./, "");
      const body = one(w, 2);
      parser.feed(name, body === undefined ? {} : decode(body));
    }
    checkRecord(!parser.cur && parser.kyokus.length, "牌谱为空或缺少终局记录");
    const log = parser.kyokus.map(dumpKyoku);
    const sanma = parser.players === 3;
    const red = meta.redCount ?? (parser.players - 1);
    const disp = (sanma ? "三" : "") + (meta.mode === 1 ? "東" : "南") + "喰" + (red ? "赤" : "");
    const names = [...(meta.names || ["AI", "AI", "AI", "AI"])];
    if (sanma) names[3] = "";
    const ts = meta.endTime ? new Date(meta.endTime * 1000).toISOString().slice(0, 19).replace("T", " ") : "";
    return {
      ver: "2.3",
      ref: meta.uuid,
      ratingc: "PF" + parser.players,
      rule: { disp, aka51: sanma || !red ? 0 : 1, aka52: red === 4 ? 2 : red ? 1 : 0, aka53: red ? 1 : 0 },
      lobby: 0,
      dan: ["", "", "", ""],
      rate: [0, 0, 0, 0],
      sx: ["C", "C", "C", sanma ? "" : "C"],
      name: names,
      sc: meta.sc || [0, 0, 0, 0, 0, 0, 0, 0],
      title: [disp, ts],
      log,
    };
  }

  // Watch only the replay RPC requested by this tab. Never submit a second
  // lobby request, retain unrelated messages, or change the game's payloads.
  const endpoint = new TextEncoder().encode(".lq.Lobby.fetchGameRecord");
  const domains = ["maj-soul.com", "majsoul.com", "mahjongsoul.com", "yo-star.com", "union-game.com"];
  const MAX_RECORD = 16 * 1024 * 1024;
  let replay = null, pending = null, saving = false, toastTimer;
  function allowed(url, scheme) {
    return url.protocol === scheme && !url.username && !url.password && (scheme === "wss:" || !url.port) &&
      domains.some(d => url.hostname === d || url.hostname.endsWith("." + d));
  }
  function toast(message, ms = 3200) {
    if (!document.body) return;
    let notice = document.getElementById("mcp-replay-notice");
    if (!notice) {
      notice = document.createElement("div");
      notice.id = "mcp-replay-notice";
      notice.setAttribute("role", "status");
      notice.style.cssText = "position:fixed;top:9%;left:50%;transform:translateX(-50%);" +
        "z-index:2147483647;pointer-events:none;max-width:85vw;overflow-wrap:anywhere;" +
        'font:15px/1.5 "Segoe UI","Microsoft YaHei",Arial,sans-serif;color:white;background:#142332ed;padding:9px 16px;' +
        "border-radius:8px;box-shadow:0 2px 12px #0005;text-align:center";
      document.body.appendChild(notice);
    }
    notice.textContent = message;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => notice.remove(), ms);
  }
  // Keep the small trigger clear of the game's settings button. Only the
  // expanded panel and trigger receive pointer events over the canvas.
  let ui, lastName = "", summary = "", checkedLast = false;
  const pinKey = "MahjongCopilot.replay.pinned";
  let pinned = false;
  try { pinned = localStorage.getItem(pinKey) === "1"; } catch { /* Storage is optional. */ }
  function render() {
    if (!ui) return;
    const status = saving ? "正在导出…" : pending ? "牌谱正在加载…" :
      summary || (replay ? "牌谱已就绪" : "请先打开牌谱回放");
    ui.status.textContent = status;
    ui.trigger.title = "牌谱下载 · " + status;
    ui.trigger.dataset.state = saving || pending ? "busy" : replay ? "ready" : "idle";
    ui.pin.textContent = pinned ? "已固定" : "固定";
    ui.pin.setAttribute("aria-pressed", String(pinned));
    ui.pin.title = pinned ? "取消固定" : "点击游戏时保持面板展开，下次启动时也展开";
    ui.save.disabled = saving;
    ui.folder.hidden = !bridge;
    ui.open.hidden = ui.filename.hidden = !lastName;
    ui.open.disabled = saving;
    ui.filename.textContent = ui.filename.title = lastName;
  }

  async function request(action, payload) {
    let message;
    try {
      const result = await bridge(action, payload);
      if (result?.ok) return result;
      message = result?.message || "操作失败，请稍后重试。";
    } catch {
      message = "无法连接 MahjongCopilot，请重新打开游戏页。";
    }
    if (action !== "last" || (!saving && !lastName)) toast(message);
  }

  async function expand(show) {
    if (!ui) return;
    ui.panel.hidden = !show;
    ui.trigger.setAttribute("aria-expanded", String(show));
    if (!show || !bridge || checkedLast || lastName || saving) return;
    checkedLast = true;
    const result = await request("last");
    if (!result) checkedLast = false;
    if (result?.name && !lastName) {
      lastName = result.name;
      render();
    }
  }

  function mount() {
    function element(parent, tag, id, text) {
      const el = document.createElement(tag);
      if (id) el.id = "mcp-replay-" + id;
      if (text) el.textContent = text;
      parent.appendChild(el);
      return el;
    }
    function button(parent, id, text, action) {
      const el = element(parent, "button", id, text);
      el.type = "button";
      el.addEventListener("click", e => {
        if (e.isTrusted) void action();
      });
      return el;
    }
    const root = element(document.documentElement, "div", null);
    root.id = "mcp-replay";
    element(root, "style", null, `
      #mcp-replay {
        all:initial; position:fixed; z-index:2147483646; top:max(10px, env(safe-area-inset-top));
        right:max(calc(clamp(64px, 5.5vw, 104px) + max(0px, 50vw - 88.89vh)), env(safe-area-inset-right));
        color:#f3f8ff; font:500 13px/1.5 "Segoe UI","Microsoft YaHei",Arial,sans-serif;
        pointer-events:none; user-select:none;
      }
      @media (min-width:calc(177.78vh + 196px)) {
        #mcp-replay {right:max(10px, env(safe-area-inset-right))}
      }
      #mcp-replay [hidden] {display:none !important}
      #mcp-replay button {
        all:unset; box-sizing:border-box; display:flex; align-items:center; justify-content:center;
        gap:7px; cursor:pointer; min-height:32px; background:#ffffff12; border-radius:7px;
      }
      #mcp-replay button:hover {background:#ffffff24}
      #mcp-replay button:focus-visible {outline:2px solid white; outline-offset:2px}
      #mcp-replay button:disabled {opacity:.6; cursor:wait}
      @media (max-width:1279px) {
        #mcp-replay-notice {top:auto !important; bottom:9%}
      }
      #mcp-replay #mcp-replay-trigger {
        pointer-events:auto; padding:0 11px; font-weight:600; border-radius:20px; background:#102031df;
        border:1px solid #d4efff36; box-shadow:0 2px 9px #05101f40;
      }
      #mcp-replay #mcp-replay-trigger:is(:hover,[aria-expanded=true]) {background:#20394c}
      #mcp-replay-trigger::after {
        content:""; width:6px; height:6px; border-radius:50%; background:#9caebf;
      }
      #mcp-replay-trigger[data-state=ready]::after {background:#6df0cc}
      #mcp-replay-trigger[data-state=busy]::after {background:#ffd286}
      #mcp-replay-panel {
        pointer-events:auto; border:1px solid #d4efff36; box-shadow:0 3px 14px #05101f40;
        background:#102031f2; border-radius:12px;
        position:absolute; right:0; top:calc(100% + 7px); box-sizing:border-box;
        width:min(236px, 100vw - 80px); max-height:calc(100vh - 62px); overflow:auto;
        padding:12px; text-align:left;
      }
      #mcp-replay-heading {display:flex; align-items:center; justify-content:space-between; gap:4px; margin:0 0 9px; color:#d2dfec}
      #mcp-replay #mcp-replay-pin {min-height:24px; padding:0 8px; font-size:12px; white-space:nowrap}
      #mcp-replay #mcp-replay-pin[aria-pressed=true] {color:#89ead3; background:#89ead31f}
      #mcp-replay #mcp-replay-save {width:100%; background:#89ead3; color:#0f3033; font-weight:650}
      #mcp-replay #mcp-replay-save:hover {background:#acf5e3}
      #mcp-replay kbd {font:600 12px "Segoe UI",sans-serif; padding:0 4px; border:1px solid #0f303370; border-radius:4px}
      #mcp-replay-filename {
        margin-top:10px; color:#bbccdb; font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
      }
      #mcp-replay-actions {display:flex; gap:6px}
      #mcp-replay-actions button {flex:1; margin-top:8px}
    `);
    const trigger = button(root, "trigger", "牌谱", () => expand(panel.hidden));
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("width", "16");
    icon.setAttribute("height", "16");
    icon.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(icon.namespaceURI, "path");
    path.setAttribute("d", "M8 1v9 M4 6l4 4 4-4 M2 10v4h12v-4");
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "#89ead3");
    path.setAttribute("stroke-width", "1.6");
    path.setAttribute("stroke-linejoin", "round");
    path.setAttribute("stroke-linecap", "round");
    icon.appendChild(path);
    trigger.prepend(icon);
    const panel = element(root, "div", "panel");
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-controls", panel.id);
    const heading = element(panel, "div", "heading");
    const status = element(heading, "div", "status");
    status.setAttribute("role", "status");
    const pin = button(heading, "pin", "固定", () => {
      pinned = !pinned;
      try { localStorage.setItem(pinKey, pinned ? "1" : "0"); } catch { /* Current tab only. */ }
      render();
    });
    const download = button(panel, "save", "下载天凤 JSON", save);
    download.setAttribute("aria-keyshortcuts", "S");
    element(download, "kbd", null, "S");
    const filename = element(panel, "div", "filename");
    const actions = element(panel, "div", "actions");
    const open = button(actions, "open", "打开文件", () => request("open"));
    open.title = "在新标签页查看上次保存的 JSON";
    const folder = button(actions, "folder", "打开文件夹", () => request("folder"));
    ui = {trigger, panel, status, pin, save: download, filename, open, folder};
    render();
    if (pinned) void expand(true);
    document.addEventListener("pointerdown", e => {
      if (e.isTrusted && !pinned && !panel.hidden && !root.contains(e.target)) void expand(false);
    }, true);
    root.addEventListener("keydown", e => {
      if (e.isTrusted && e.key === "Escape" && !panel.hidden) {
        void expand(false);
        trigger.focus();
      }
    });
  }
  function frame(data) {
    if (data instanceof ArrayBuffer) return new Uint8Array(data);
    if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
    return null;
  }
  function watch(socket, index) {
    if (pending) pending.abort();
    replay = null;
    summary = "";
    const request = new AbortController();
    pending = request;
    render();
    const signal = request.signal;
    const timeout = setTimeout(() => request.abort(), 60000);
    signal.addEventListener("abort", () => {
      clearTimeout(timeout);
      if (pending === request) pending = null;
      render();
    }, { once: true });
    socket.addEventListener("close", () => request.abort(), { signal });
    socket.addEventListener("message", async event => {
      try {
        const data = event.data;
        if (data instanceof Blob && data.size > MAX_RECORD) return;
        const b = frame(data instanceof Blob ? await data.arrayBuffer() : data);
        if (signal.aborted || !b || b.length < 4 || b[0] !== 3 ||
            (b[1] | (b[2] << 8)) !== index) return;
        request.abort();
        checkRecord(b.length <= MAX_RECORD);
        const wrapper = decode(b.subarray(3));
        const result = decodeRecord(one(wrapper, 2));
        checkRecord(/^[a-zA-Z0-9_-]{1,100}$/.test(result.uuid));
        replay = result;
        render();
        toast("牌谱已就绪 · 按 S 导出天凤 JSON", 2200);
      } catch {
        if (!signal.aborted) request.abort();
        toast("未能读取这份牌谱，请重新打开回放。");
      }
    }, { signal, capture: true });
  }
  const nativeSend = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) {
    const result = Reflect.apply(nativeSend, this, arguments);
    try {
      const b = frame(data);
      // Mahjong Soul request header: type, index (LE), then Wrapper.name.
      if (b && b[0] === 2 && b[3] === 10 && b[4] === endpoint.length &&
          endpoint.every((v, i) => b[5 + i] === v) && allowed(new URL(this.url), "wss:")) {
        watch(this, b[1] | (b[2] << 8));
      }
    } catch { /* The game always receives the original WebSocket result. */ }
    return result;
  };

  async function replayData(record) {
    if (record.data?.length) return record.data;
    // Long games can be served separately by the game. Use the browser's
    // cache where available. Never forward credentials or follow redirects.
    const url = new URL(record.dataUrl, location.href);
    checkRecord(allowed(url, "https:"));
    const response = await fetch(url, {credentials: "omit", redirect: "error", cache: "force-cache",
      referrerPolicy: "no-referrer", signal: AbortSignal.timeout(20000)});
    checkRecord(response.ok && response.body);
    const reader = response.body.getReader();
    const parts = [];
    let count = 0;
    try {
      for (;;) {
        const {value, done} = await reader.read();
        if (done) break;
        count += value.length;
        checkRecord(count <= MAX_RECORD);
        parts.push(value);
      }
    } finally {
      await reader.cancel();
    }
    return new Uint8Array(await new Blob(parts).arrayBuffer());
  }

  async function save() {
    if (saving) return;
    const selected = replay;
    if (!selected) {
      toast(pending ? "牌谱正在加载，请稍后按 S。" : "请先在雀魂中打开要保存的牌谱回放。");
      return;
    }
    saving = true;
    render();
    try {
      const data = await replayData(selected);
      if (selected !== replay) return; // A new replay was opened before this one finished.
      const log = convert(data, selected);
      if (bridge) {
        const result = await request("save", JSON.stringify(log, null, 2));
        if (!result) return;
        lastName = result.name;
        if (selected === replay) summary = "已保存 · 共 " + log.log.length + " 局";
        toast("已保存到 replays/" + lastName);
        void expand(true);
        return;
      }
      const blob = new Blob([JSON.stringify(log, null, 2)], {type: "application/json"});
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "MahjongSoul-" + selected.uuid + ".json";
      link.hidden = true;
      document.body.appendChild(link);
      toast("正在导出牌谱，共 " + log.log.length + " 局…");
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch {
      toast("这份牌谱未能导出。请确认已完整加载普通三人或四人回放。", 4800);
    } finally {
      saving = false;
      render();
    }
  }
  // An earlier 0.7.4 copy already listens on document in the capture phase.
  // Intercept just its export shortcut at window, leaving text entry alone.
  window.addEventListener("keydown", e => {
    if (!e.isTrusted || e.repeat || e.isComposing || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey ||
        !(e.code === "KeyS" || e.key === "s" || e.key === "S")) return;
    const target = e.composedPath()[0];
    if (target?.isContentEditable || target?.closest?.("input, textarea, select, [role=textbox]")) return;
    if (legacy) e.stopPropagation();
    void save();
  }, true);
  if (!legacy) Object.defineProperty(window, installed, {value: true});
  // Tampermonkey can start before Playwright. Accept the local bridge once,
  // without sharing it or installing a second socket or keyboard listener.
  Object.defineProperty(window, panelInstalled, {value: connect => {
    if (bridge || typeof connect !== "function") return;
    bridge = connect;
    render();
    if (ui && !ui.panel.hidden) void expand(true);
  }});
  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount, {once: true});
})();
