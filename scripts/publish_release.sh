#!/usr/bin/env bash
# Run from dist on GitHub Actions. A failed GitHub POST may still create the draft.
# Resume only a matching bot-owned draft. Never overwrite existing assets.
set -euo pipefail
[[ "$GITHUB_REPOSITORY" == NiuYihan1999/MahjongCopilot && "$GITHUB_REF" == refs/heads/main ]]
[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
base="https://api.github.com/repos/$GITHUB_REPOSITORY"
file=MahjongCopilot-windows-x64.zip
manifest=MahjongCopilot-windows-x64.manifest.json
sha256sum --check "$file.sha256"
[[ "v$(unzip -p "$file" version | tr -d '\r\n')" == "$TAG" ]]
jq -e --arg tag "$TAG" --arg hash "$(sha256sum "$file" | cut -d' ' -f1)" \
  '.format == 1 and (.files | length) > 0 and ("v" + .version) == $tag and .archive_sha256 == $hash' "$manifest"
assets=("$file" "$file.sha256" "$manifest")
shopt -s nullglob
patches=(MahjongCopilot-patch-from-v*.zip)
assets+=("${patches[@]}")
notes='初次使用请下载 MahjongCopilot-windows-x64.zip，完整解压到独立的可写目录，双击 MahjongCopilot.exe。已使用 v0.7.3 或更高版本时，通过「帮助 → 检查更新」按文件增量更新。清单和校验文件由程序自动读取。'
if [[ "$TAG" == "v0.7.5" ]]; then
  notes+=$'\n\n游戏页右上角常驻「牌谱」，点「固定」可保持面板展开。打开回放后按 S 或点「下载天凤 JSON」直接保存到 replays。「打开文件」在新标签页查看 JSON，「打开文件夹」进入真实保存目录。以前保存在 replays 的文件可以继续使用。'
elif [[ "$TAG" == "v0.7.4" ]]; then
  notes+=$'\n\n打开雀魂牌谱回放，看到提示后按 S 导出天凤 JSON。「帮助 → 打开牌谱目录」可查看文件。脚本从首次加载就生效，无需刷新。可选的 Tampermonkey 安装与导入入口也在「帮助」里。'
fi
if (( ${#patches[@]} )); then
  notes+=$'\n\n旧版升级可下载与当前版本对应的 patch-from 小补丁，退出程序及其浏览器，将补丁内容解压到原 EXE 所在目录并覆盖。补丁只适用于对应版本的完整便携目录。请先备份原目录。'
fi
api() { curl -fsS -H "Authorization: Bearer $GH_TOKEN" -H "Accept: application/vnd.github+json" "$@"; }
get() { api --retry 3 "$@"; }
at_head() { test "$(get "$base/commits/main" | jq -r .sha)" = "$GITHUB_SHA"; }
at_head
title="MahjongCopilot $TAG · Windows x64 Portable"
payload=$(jq -n --arg tag "$TAG" --arg sha "$GITHUB_SHA" --arg title "$title" --arg notes "$notes" \
  '{tag_name:$tag,target_commitish:$sha,name:$title,body:$notes,draft:true,prerelease:false}')
lookup() {
  get "$base/releases?per_page=100" | jq -ce --arg tag "$TAG" --arg sha "$GITHUB_SHA" --arg title "$title" '
    [.[] | select(.tag_name == $tag)] |
    if length == 0 then {id:0}
    elif length == 1 and .[0].author.login == "github-actions[bot]" and .[0].target_commitish == $sha
        and .[0].name == $title and .[0].prerelease == false then .[0]
    else error("Refusing to change an unrelated release") end'
}
release=$(lookup)
if [[ $(jq -r .id <<<"$release") == 0 ]]; then
  api -H "Content-Type: application/json" -d "$payload" "$base/releases" -o /dev/null || true
  for wait in 1 3 6 10; do
    sleep "$wait"
    release=$(lookup)
    if [[ $(jq -r .id <<<"$release") != 0 ]]; then break; fi
  done
fi
id=$(jq -r .id <<<"$release")
[[ "$id" =~ ^[1-9][0-9]*$ ]]
url="$base/releases/$id"
for asset in "${assets[@]}"; do
  [[ "$asset" =~ ^[A-Za-z0-9.-]+$ && -f "$asset" && ! -L "$asset" ]]
  digest="sha256:$(sha256sum "$asset" | cut -d' ' -f1)"
  for attempt in 1 2 3; do
    found=$(get "$url/assets" | jq -r --arg name "$asset" '.[] | select(.name == $name) | .digest')
    if [[ "$found" == "$digest" ]]; then break; fi
    [[ -z "$found" && $(jq -r .draft <<<"$release") == true ]]
    api -X POST --upload-file "$asset" -H 'Content-Type: application/octet-stream' \
      "https://uploads.github.com/repos/$GITHUB_REPOSITORY/releases/$id/assets?name=$asset" -o /dev/null || sleep 5
    sleep 2
  done
  get "$url/assets" | jq -e --arg f "$asset" --arg d "$digest" 'any(.[]; .name == $f and .state == "uploaded" and .digest == $d)'
  echo "Verified $asset $digest"
done
test "$(get "$url/assets" | jq length)" = "${#assets[@]}"
at_head
for attempt in 1 2 3; do
  if [[ $(get "$url" | jq -r .draft) == false ]]; then break; fi
  api -X PATCH -H 'Content-Type: application/json' -d '{"draft":false,"make_latest":"true"}' "$url" -o /dev/null || sleep 5
  sleep 2
done
get "$base/releases/latest" | jq -e --arg id "$id" '.draft == false and (.id|tostring) == $id'
