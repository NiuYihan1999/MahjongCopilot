"use strict";
const fs = require("node:fs");
const assert = require("node:assert/strict");
const test = require("node:test");
const path = require("node:path");
const read = name => fs.readFileSync(path.join(__dirname,name), "utf8");
const source = read("../resources/MahjongCopilot-Replay.user.js");
const core = source.slice(source.indexOf("// ---- generic protobuf"), source.indexOf("// Watch only the replay RPC"));
const {convert, decodeRecord, decode, psub, psubs, one} =
  Function(core + "\nreturn {convert, decodeRecord, decode, psub, psubs, one};")();
const raw = Buffer.from(read("fixtures/replay.res.b64"),"base64");
const meta = decodeRecord(raw);
const golden = JSON.parse(read("fixtures/replay.expected.json"));

function varint(n) {
  let v = BigInt.asUintN(64, BigInt(n));
  const out = [];
  while (v > 127n) { out.push(Number(v & 127n) | 128); v >>= 7n; }
  return Buffer.from([...out, Number(v)]);
}
const cat = (...items) => Buffer.concat(items);
const v = (n,val) => cat(varint(n*8), varint(val));
function b(n,val) {
  const data = Buffer.from(val);
  return cat(varint(n*8+2),varint(data.length),data);
}
const wrap = (name,...fields) => cat(b(1,".lq."+name),b(2,cat(...fields)));
const detail = (...records) => wrap("GameDetailRecords", ...records.map(x=>b(1,x)));
const actions = (...records) => wrap("GameDetailRecords",v(2,210715),b(3,b(3,"")),b(3,v(2,2)),
  ...records.map(x=>b(3,b(3,x))));
const newRound = wrap("RecordNewRound",v(1,1),v(2,2),v(3,1),b(16,"1p"),
  ...[0,1,2].map(()=>v(5,35000)),
  ...[0,1,2].map(seat=>cat(...Array.from({length: seat===2?14:13},(_,i)=>
     b(7+seat, i===13 ? "4z" : (i%9+1)+(seat===0?"p":"s"))))));
const kita = wrap("RecordBaBei",v(1,2),v(8,1));
const draw = (seat,t) => wrap("RecordDealTile",v(1,seat),b(2,t));
const discard = (seat,t) => wrap("RecordDiscardTile",v(1,seat),b(2,t));
const hu = (seat,zimo) => wrap("RecordHule", b(1,cat(v(4,seat),v(5,+zimo),v(6,+(seat===2)),
  v(11,2),v(13,30),v(15,2000),v(16,1000),v(17,500), b(12,cat(v(3,10),v(2,1))))));
const end = wrap("RecordNoTile");
const sanmaHead = cat(b(1,"sanma"),v(3,1000),
  b(5,cat(b(2,cat(v(1,1),b(6,v(3,2)))), b(3,v(1,123)))), b(11,b(3,"A")),
  b(12,cat(...[1,2,0].map(seat=>b(1,cat(v(1,seat),v(2,(seat-1)*1000),v(3,35000)))))));
const bytes = actions(newRound,kita,draw(2,"5p"),discard(2,"5p"),draw(0,"4p"),hu(0,true));
const sanma = decodeRecord(cat(b(3,sanmaHead),b(4,bytes)));
test("reference four-player actions and legacy records",()=>{
  assert.equal(meta.uuid,"sample");
  const t=convert(meta.data,meta);
  assert.equal(t.ratingc,"PF4");
  assert.deepEqual(t.log,golden);
  const parts = psubs(psub(decode(meta.data),2),3).map(a=>one(a,3));
  assert.deepEqual(convert(detail(...parts),meta).log,golden);
  assert.deepEqual(convert(actions(...parts),meta).log,golden);
});
test("metadata-only data_url",()=>{
  const m=decodeRecord(cat(b(3,sanmaHead),b(5,"https://example.invalid/game")));
  assert.equal(m.data,undefined);
  assert.equal(m.dataUrl,"https://example.invalid/game");
  assert.equal(m.playerCount,3);
});
test("sanma padding, kita, self wind past West, no tsumo loss and honba",()=>{
  const t=convert(sanma.data,sanma), k=t.log[0];
  assert.equal(t.ratingc,"PF3");
  assert.deepEqual(t.name,["A","AI","AI",""]);
  assert.deepEqual(t.sc,[35000,-1,35000,0,35000,1,0,0]);
  assert.deepEqual(t.rule,{disp:"三東喰赤",aka51:0,aka52:1,aka53:1});
  assert.deepEqual(k[0],[6,1,0]);
  assert.deepEqual(k[1],[35000,35000,35000,0]);
  assert.deepEqual(k[11],[44,25]);
  assert.deepEqual(k[12],["f44",25]);
  assert.deepEqual(k.slice(13,16),[[],[],[]]);
  assert.deepEqual(k[16],["和了",[2300,-900,-1400,0],[0,0,0,"30符2飜800-1300点","自風 南(1飜)"]]);
  assert.equal(sanma.names[3],"AI");
});
test("sanma tsumo loss, dealer tsumo, robbing kita, honba on ron",()=>{
  const loss={...sanma,tsumoLossOff:false};
  assert.deepEqual(convert(bytes,loss).log[0][16][1],[1700,-600,-1100,0]);
  const dealer=detail(newRound,kita,draw(2,"5p"),hu(2,true));
  assert.deepEqual(convert(dealer,loss).log[0][16][1],[-600,-600,1200,0]);
  assert.deepEqual(convert(dealer,sanma).log[0][16][1],[-900,-900,1800,0]);
  const ron=convert(detail(newRound,kita,hu(0,false)),loss).log[0][16];
  assert.deepEqual(ron[1],[2200,0,-2200,0]);
  assert.deepEqual(ron[2].slice(0,3),[0,2,0]);
});
test("missing and truncated records, unknown mode and corrupt wire",()=>{
  for(const bytes of [Buffer.alloc(0), raw.subarray(0,-1), Buffer.from([0x80]),Buffer.from([0x0a,0xff,0x1]),
    Buffer.from([0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0x80,0]),b(3,sanmaHead)])
    assert.throws(()=>decodeRecord(bytes));
  for(const bytes of [Buffer.alloc(0),detail(),actions(),detail(end),detail(newRound),detail(newRound,newRound,end),
    detail(newRound,end,newRound), detail(newRound,wrap("RecordUnknown"),end),detail(newRound,wrap("RecordHule")),
    detail(newRound,discard(3,"9p"),end),detail(newRound,discard(1,"?"),end),detail(newRound,end).subarray(0,-1)])
    assert.throws(()=>convert(bytes,sanma));
  assert.throws(()=>convert(detail(newRound,end),meta));
});
