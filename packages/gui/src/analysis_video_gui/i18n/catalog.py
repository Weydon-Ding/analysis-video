"""字符串目录按键并排维护各语言，便于核对遗漏及语义。HTML 保留在句中以支持语序调整，所有语言使用一致的 str.format 占位符。"""

CATALOG: dict[str, dict[str, str]] = {

    # 启动界面（app.py）。
    "app.description": {
        "zh": "analysis-video 结果检查与校正界面（控制中心及独立多窗口）",
        "en": "Review/correct analysis-video outputs (hub + independent windows)",
        "ja": "analysis-video 成果物の検証・修正 GUI (ハブ + 独立マルチウィンドウ)",
    },
    "app.arg.path": {
        "zh": "源视频文件或 .analysis 目录",
        "en": "Source video file, or an .analysis directory",
        "ja": "元の動画ファイル、または .analysis ディレクトリ",
    },
    "app.err.no_state": {
        "zh": "错误：{out_dir} 中没有 state.json — 请先使用 analysis-video 分析",
        "en": "Error: no state.json in {out_dir} — run analysis-video on it first",
        "ja": "エラー: {out_dir} に state.json がありません — 先に analysis-video で解析してください",
    },
    "app.err.schema": {
        "zh": "错误：{out_dir} 的分析格式与当前版本不兼容"
              "（需要：{expected} / 实际：{found}）— 请在新目录中重新分析",
        "en": "Error: the analysis in {out_dir} is not in this version's format "
              "(need {expected}, found {found}) — re-run the analysis into a new directory",
        "ja": "エラー: {out_dir} の解析形式がこのバージョンと一致しません "
              "(必要: {expected} / 検出: {found}) — 新しいディレクトリで解析し直してください",
    },
    "app.err.source_missing": {
        "zh": "错误：找不到 state.json 记录的源视频：{src}",
        "en": "Error: source video from state.json not found: {src}",
        "ja": "エラー: state.json の元動画が見つかりません: {src}",
    },
    "app.err.no_file": {
        "zh": "错误：文件不存在：{path}",
        "en": "Error: no such file: {path}",
        "ja": "エラー: ファイルがありません: {path}",
    },
    "app.warn.no_outputs": {
        "zh": "警告：{out_dir} 中没有分析产物 — 仅播放器可用"
              "（请先执行 frames 阶段）",
        "en": "Warning: no analysis outputs in {out_dir} — only the player will work "
              "(run the frames stage first)",
        "ja": "警告: {out_dir} に解析成果物がありません — プレーヤーのみ利用できます "
              "(先に frames ステージを実行してください)",
    },

    # 窗口名称（session.REGISTRY）。
    "win.player": {"zh": "① 播放器", "en": "① Player", "ja": "① プレーヤー"},
    "win.frame_sync": {"zh": "② 帧同步", "en": "② Frame sync", "ja": "② フレーム同期"},
    "win.dialogue": {"zh": "③ 对白同步", "en": "③ Dialogue sync", "ja": "③ 台詞同期"},
    "win.timeline": {"zh": "④ 时间线", "en": "④ Timeline", "ja": "④ タイムライン"},
    "win.gallery": {"zh": "⑤ 图库", "en": "⑤ Gallery", "ja": "⑤ ギャラリー"},
    "win.compare": {"zh": "⑥ 对比报告", "en": "⑥ Compare report", "ja": "⑥ 比較レポート"},

    # 标记类型（session.MARK_KINDS）。
    "mark.frame": {"zh": "保留帧", "en": "Kept frames", "ja": "採用フレーム"},
    "mark.rejected": {"zh": "淘汰候选", "en": "Rejected", "ja": "却下候補"},
    "mark.screen": {"zh": "画面开始", "en": "Screen starts", "ja": "画面開始"},
    "mark.flag": {"zh": "GT 标记", "en": "GT flags", "ja": "GT フラグ"},
    "mark.requested": {"zh": "按需提取", "en": "Requested", "ja": "指定抽出"},
    "mark.transition": {"zh": "切换区间", "en": "Transitions", "ja": "遷移区間"},
    "mark.segment": {"zh": "STT 片段", "en": "STT segments", "ja": "STT セグメント"},
    "mark.described": {
        "zh": "{label} {index}/{total} · t={time:.2f}",
        "en": "{label} {index}/{total} · t={time:.2f}",
        "ja": "{label} {index}/{total} · t={time:.2f}",
    },

    # 检测依据显示名，对应 metadata.sources 标识。GUI 管理名称、颜色与顺序；动态 reject_reason 诊断代码原样显示，避免引入字符串解析耦合。
    "source.screen-start": {"zh": "画面开始", "en": "screen start", "ja": "画面開始"},
    "source.screen-end": {"zh": "画面结束", "en": "screen end", "ja": "画面終了"},
    "source.initial": {"zh": "初始画面", "en": "initial", "ja": "初期画面"},

    # 控制中心。
    "hub.title": {
        "zh": "analysis-video 控制中心 — {name}",
        "en": "analysis-video hub — {name}",
        "ja": "analysis-video ハブ — {name}",
    },
    # 来源行由名称、值与按钮组成。
    "hub.loc.name": {"zh": "<b>{name}</b>:", "en": "<b>{name}</b>:",
                     "ja": "<b>{name}</b>:"},
    "hub.loc.origin": {"zh": "来源", "en": "Source", "ja": "元"},
    "hub.loc.video_file": {"zh": "视频文件", "en": "Video file", "ja": "動画ファイル"},
    "hub.loc.subtitle": {"zh": "字幕", "en": "Subtitle", "ja": "字幕"},
    "hub.loc.open_url": {
        "zh": "在浏览器中打开",
        "en": "Open in browser",
        "ja": "ブラウザで開く",
    },
    # 文件管理器名称和行为因平台不同，Linux 只能打开目录，文案须与实际一致。
    "hub.loc.reveal_macos": {
        "zh": "在 Finder 中显示",
        "en": "Show in Finder",
        "ja": "Finder で表示",
    },
    "hub.loc.reveal_windows": {
        "zh": "在资源管理器中显示",
        "en": "Show in Explorer",
        "ja": "エクスプローラーで表示",
    },
    "hub.loc.reveal_other": {
        "zh": "打开文件夹",
        "en": "Open folder",
        "ja": "フォルダを開く",
    },
    "hub.loc.copy_hint": {
        "zh": "点击复制到剪贴板",
        "en": "Click to copy to the clipboard",
        "ja": "クリックするとクリップボードにコピーします",
    },
    # 复制反馈只说明字段名，不重复长路径，避免状态行换行使窗口高度跳动。
    "hub.loc.copied": {
        "zh": "已复制 — {name}",
        "en": "Copied — {name}",
        "ja": "コピーしました — {name}",
    },
    "hub.loc.gone": {
        "zh": "此位置没有文件 — 可能已移动或删除",
        "en": "No file at this location — moved or deleted",
        "ja": "この場所にファイルがありません — 移動または削除されました",
    },
    "hub.loc.no_url": {
        "zh": "未找到来源 URL — 下载时使用 yt-dlp 的"
              " --write-info-json 或 --embed-metadata 可保存来源信息",
        "en": "No source URL found — download with yt-dlp's --write-info-json or "
              "--embed-metadata to keep it next to the file",
        "ja": "元の URL は見つかりませんでした — ダウンロード時に yt-dlp の "
              "--write-info-json または --embed-metadata を使うとファイルの隣に残ります",
    },
    "hub.loc.no_resolver": {
        "zh": "无法确定来源 URL — 核心包（analysis-video）缺少来源解析器，"
              "请更新核心包",
        "en": "Cannot check the source URL — this analysis-video core has no origin "
              "resolver. Upgrade the core",
        "ja": "元の URL を確認できません — コア (analysis-video) に出所リゾルバが "
              "ありません。コアを更新してください",
    },
    "hub.language": {"zh": "语言", "en": "Language", "ja": "言語"},
    "hub.windows_group": {
        "zh": "窗口（勾选以打开）",
        "en": "Windows (checked = open)",
        "ja": "ウィンドウ (チェック = 開く)",
    },
    "hub.save_layout": {"zh": "保存布局", "en": "Save layout", "ja": "レイアウト保存"},
    "hub.restore_layout": {"zh": "恢复布局", "en": "Restore layout", "ja": "レイアウト復元"},
    "hub.shortcuts": {"zh": "快捷键（?）", "en": "Shortcuts (?)", "ja": "ショートカット (?)"},
    "hub.units_group": {"zh": "分析单元", "en": "Analysis unit", "ja": "解析単位"},
    "hub.unit_item": {
        "zh": "{name}  ({span})",
        "en": "{name}  ({span})",
        "ja": "{name}  ({span})",
    },
    "hub.unit_span_full": {"zh": "完整视频", "en": "whole video", "ja": "動画全体"},
    "hub.unit_span_range": {
        "zh": "{start:.1f}~{end:.1f} 秒",
        "en": "{start:.1f}~{end:.1f}s",
        "ja": "{start:.1f}~{end:.1f}秒",
    },
    "hub.unit_note_many": {
        "zh": "各单元相互独立 — 区间重叠时，同一时刻在不同单元中"
              "可能有不同的划分。",
        "en": "Units are independent — where ranges overlap, the same instant can be "
              "split differently in each unit.",
        "ja": "各単位は互いに独立です — 区間が重なると、同じ時刻でも単位ごとに "
              "違う切れ方になることがあります。",
    },
    "hub.unit_note_one": {
        "zh": "只有一个分析单元（可在 CLI 中通过 --range 添加局部分析）。",
        "en": "Only one analysis unit (add partial analyses with --range in the CLI).",
        "ja": "解析単位は 1 つだけです (CLI の --range で部分解析を追加できます)。",
    },
    "hub.unit_note_none": {
        "zh": "没有分析单元 — 请先运行 frames。",
        "en": "No analysis unit — run frames first.",
        "ja": "解析単位がありません — 先に frames を実行してください。",
    },
    "hub.status": {
        "zh": "单元 <b>{unit}</b> · 区间 {start:.1f}~{end:.1f} 秒<br>"
              "画面 {screens} · 保留 {frames} / 淘汰 {rejected} · 片段 {segments}<br>"
              "<span style='color:gray'>正在监视产物变化 — CLI 重新分析后自动刷新</span>",
        "en": "Unit <b>{unit}</b> · range {start:.1f}~{end:.1f}s<br>"
              "screens {screens} · kept {frames} / rejected {rejected} · "
              "segments {segments}<br>"
              "<span style='color:gray'>Watching outputs — refreshes automatically when "
              "the CLI re-analyzes</span>",
        "ja": "単位 <b>{unit}</b> · 区間 {start:.1f}~{end:.1f}秒<br>"
              "画面 {screens} · 採用 {frames} / 却下 {rejected} · セグメント {segments}<br>"
              "<span style='color:gray'>成果物を監視中 — CLI の再解析で自動更新</span>",
    },
    "hub.status_none": {
        "zh": "<span style='color:#c60'>没有 metadata.json — 请先执行 frames"
              " 阶段（仅播放器可用）</span>",
        "en": "<span style='color:#c60'>No metadata.json — run the frames stage first "
              "(only the player is usable)</span>",
        "ja": "<span style='color:#c60'>metadata.json がありません — 先に frames ステージを "
              "実行してください (プレーヤーのみ利用可)</span>",
    },

    # 快捷键帮助。
    "help.title": {
        "zh": "键盘快捷键",
        "en": "Keyboard shortcuts",
        "ja": "キーボードショートカット",
    },
    "help.body": {
        "zh": """[播放]                              [精确跳转到标记]
Space / K      播放 / 暂停              ↓ / ↑      下一个/上一个标记（所有启用类型）
← / →          后退/前进 5 秒           N / ⇧N     下一个/上一个保留帧
J / L          后退/前进 10 秒          G / ⇧G     下一个/上一个 GT 标记
, / .          逐帧步进
⇧, / ⇧.        降低/提高倍速            R          隐藏/显示淘汰候选
0~9            跳转至 0~90% 位置        F          添加/移除 GT 标记
Home/End       开始/结束                ?          本帮助
M              静音

通过时间线图例的复选框选择 ↓/↑ 遍历的标记类型（STT 片段通常有数百个，默认排除）。
点击时间线会吸附至附近标记；跳转后，视口会跟随移到屏幕之外的播放游标。

GT 标记是人工标注的“此处应该提取画面”。⑥ 对比报告将其与检测结果对比，
计算召回率（漏检）和精确率（多余检测）。在同一位置再次按 F，
或按住 Shift 点击时间线上的 ▼，可取消标记。

拖动播放器滑块或时间线时，画面会实时跟随。
时间线工具：V 拖动定位 / H 平移 / Z 缩放；按住 Space 拖动可临时平移。
滚轮缩放；也可使用工具栏的倍率滑块、＋－和 ⤢ 全景按钮。""",
        "en": """\
[Playback]                             [Jump precisely to marks]
Space / K      Play / pause            ↓ / ↑      Next/prev mark (every enabled kind)
← / →          Back / forward 5s       N / ⇧N     Next/prev kept frame
J / L          Back / forward 10s      G / ⇧G     Next/prev GT flag
, / .          Step one frame
⇧, / ⇧.        Speed down / up         R          Hide/show rejected candidates
0~9            Jump to 0~90% point     F          Add/remove GT flag (toggle)
Home/End       Start / end             ?          This help
M              Mute

Which kinds ↓/↑ sweeps is chosen by the checkboxes in the timeline legend (STT
segments run to the hundreds, so they are off by default). Clicking the timeline
also snaps to the nearest mark, and after a jump the viewport follows a playhead
that scrolled out of view.

GT flag = a human marking "this scene had to be extracted". The ⑥ compare report
matches them against the detector to compute recall (what was missed) and
precision (what was superfluous). Press F again at the same spot, or ⇧-click the
▼ in the timeline, to undo one.

The player slider and the timeline scrub live — the picture follows while you drag.
Timeline only:  V scrub · H pan · Z zoom tool / hold Space + drag = temporary pan
                wheel = zoom in/out (toolbar has a zoom slider, ＋－, ⤢ fit all)""",
        "ja": """\
[再生]                              [マークへ正確に移動]
Space / K      再生・一時停止           ↓ / ↑      次/前のマーク (有効な種類すべて)
← / →          5秒 戻る/進む            N / ⇧N     次/前の採用フレーム
J / L          10秒 戻る/進む           G / ⇧G     次/前の GT フラグ
, / .          1フレームずつ移動
⇧, / ⇧.        再生速度 下げ/上げ       R          却下候補の非表示/表示
0~9            0~90% 地点へジャンプ     F          GT フラグ 追加/削除(トグル)
Home/End       先頭/末尾                ?          このヘルプ
M              ミュート

↓/↑ がたどる種類はタイムライン凡例のチェックボックスで選びます (STT セグメントは
数百件になるため既定では除外)。タイムラインのクリックも近くのマークに吸着し、
ジャンプで画面外に出た再生カーソルにはビューポートが追従します。

GT フラグ = 「この場面は必ず抽出されるべきだ」という人間の正解。⑥ 比較レポートが
検出結果と突き合わせて recall (取りこぼし)・precision (余分) を算出します。
同じ位置で F をもう一度押すか、タイムラインの ▼ を ⇧クリックすると取り消せます。

プレーヤーのスライダーとタイムラインは、ドラッグ中も映像がリアルタイムで追従します。
タイムライン専用:  V スクラブ · H 移動 · Z 拡大ツール / Space 長押し+ドラッグ = 一時移動
                   ホイール = 拡大・縮小 (ツールバーの倍率スライダー·＋－·⤢ 全体表示)""",
    },

    # 播放器。
    "player.slider_tip": {
        "zh": "拖动时画面实时跟随",
        "en": "Drag and the picture follows in real time",
        "ja": "ドラッグすると映像がリアルタイムで追従します",
    },
    "player.mute_tip": {"zh": "静音（M）", "en": "Mute (M)", "ja": "ミュート (M)"},
    "player.rate_tip": {"zh": "播放倍速（⇧, / ⇧.）", "en": "Playback speed (⇧, / ⇧.)",
                        "ja": "再生速度 (⇧, / ⇧.)"},

    # 帧同步。
    "fsync.no_frame": {
        "zh": "此区间没有保留帧\n（位于首帧之前，或缺少元数据）",
        "en": "No kept frame for this span\n(before the first frame, or no metadata)",
        "ja": "この区間に採用フレームはありません\n(最初のフレームより前、または metadata なし)",
    },
    "fsync.no_image": {
        "zh": "图片文件不存在", "en": "Image file missing", "ja": "画像ファイルがありません",
    },
    "fsync.head": {
        "zh": "<b>t={time}</b>（{clock}）&nbsp; 区间 {start}~{end} 秒 &nbsp; yavg {yavg}",
        "en": "<b>t={time}</b> ({clock}) &nbsp; span {start}~{end}s &nbsp; yavg {yavg}",
        "ja": "<b>t={time}</b> ({clock}) &nbsp; 区間 {start}~{end}秒 &nbsp; yavg {yavg}",
    },
    "fsync.detected": {
        "zh": "<b>检测依据：</b>{sources}",
        "en": "<b>Detected by:</b> {sources}",
        "ja": "<b>検出:</b> {sources}",
    },
    "fsync.reason": {
        "zh": "★ <b>reason:</b> {reason}",
        "en": "★ <b>reason:</b> {reason}",
        "ja": "★ <b>reason:</b> {reason}",
    },
    "fsync.trigger_dialogue": {
        "zh": "▸ <b>触发对白</b>（{clock}）：{text}",
        "en": "▸ <b>Trigger line</b> ({clock}): {text}",
        "ja": "▸ <b>トリガー台詞</b> ({clock}): {text}",
    },
    "fsync.dialogue_count": {
        "zh": "<b>区间对白：</b>{count} 条 — 见对白同步窗口",
        "en": "<b>Lines in span:</b> {count} — see the dialogue sync window",
        "ja": "<b>区間の台詞:</b> {count}件 — 台詞同期ウィンドウを参照",
    },
    "fsync.rejected_head": {
        "zh": "<hr><b>此区间的淘汰候选</b>（按 R 隐藏）：",
        "en": "<hr><b>Rejected candidates in this span</b> (R hides them):",
        "ja": "<hr><b>この区間の却下候補</b> (R で非表示):",
    },
    "fsync.rejected_item": {
        "zh": "<span style='color:#a55'>✗ t={time} — {reason}{extra}</span>",
        "en": "<span style='color:#a55'>✗ t={time} — {reason}{extra}</span>",
        "ja": "<span style='color:#a55'>✗ t={time} — {reason}{extra}</span>",
    },

    # 图库。
    "gallery.status": {
        "zh": "帧 {total} 张{suffix}（R：切换是否包含淘汰帧）",
        "en": "{total} frames{suffix} (R: toggle rejected)",
        "ja": "フレーム {total} 枚{suffix} (R: 却下を含める切替)",
    },
    "gallery.loading": {
        "zh": " — 正在加载 {done}/{total}",
        "en": " — loading {done}/{total}",
        "ja": " — 読み込み中 {done}/{total}",
    },

    # 对比报告。
    "compare.tolerance": {"zh": "容差（秒）：", "en": "Tolerance (s):", "ja": "許容誤差(秒):"},
    "compare.tolerance_tip": {
        "zh": "将 GT 标记与检测帧视为匹配的时间误差（Esc：结束编辑）",
        "en": "How far apart a GT flag and a detected frame may be and still match "
              "(Esc: leave the field)",
        "ja": "GT フラグと検出フレームを同一とみなす時間差 (Esc: 編集終了)",
    },
    "compare.add_flag": {
        "zh": "添加/移除当前时间点的标记（F）",
        "en": "Add/remove flag at playhead (F)",
        "ja": "現在位置のフラグ 追加/削除 (F)",
    },
    "compare.delete_selected": {"zh": "删除选中项", "en": "Delete selected", "ja": "選択を削除"},
    "compare.export": {
        "zh": "导出 compare.json",
        "en": "Export compare.json",
        "ja": "compare.json を書き出す",
    },
    "compare.col_gt": {"zh": "GT 标记", "en": "GT flag", "ja": "GT フラグ"},
    "compare.col_detected": {"zh": "匹配的检测", "en": "Matched detection", "ja": "対応する検出"},
    "compare.col_gap": {"zh": "Δ（秒）", "en": "Δ (s)", "ja": "Δ(秒)"},
    "compare.col_verdict": {"zh": "判定", "en": "Verdict", "ja": "判定"},
    "compare.summary": {
        "zh": "单元 {unit}（{start:.0f}~{end:.0f} 秒）{scope}<br>"
              "GT {n_flags} 个 · 检测 {n_detected} 个 &nbsp;|&nbsp; "
              "<b>精确率 {precision}</b>（检测中接近 GT 的比例）&nbsp; "
              "<b>召回率 {recall}</b>（GT 中被检测到的比例）",
        "en": "Unit {unit} ({start:.0f}~{end:.0f}s){scope}<br>"
              "GT {n_flags} · detected {n_detected} &nbsp;|&nbsp; "
              "<b>precision {precision}</b> (detections near a GT flag) &nbsp; "
              "<b>recall {recall}</b> (GT flags that were detected)",
        "ja": "単位 {unit} ({start:.0f}~{end:.0f}秒){scope}<br>"
              "GT {n_flags}件 · 検出 {n_detected}件 &nbsp;|&nbsp; "
              "<b>precision {precision}</b> (検出のうち GT 近傍の割合) &nbsp; "
              "<b>recall {recall}</b> (GT のうち検出された割合)",
    },
    "compare.scope_excluded": {
        "zh": " · 已排除区间外的 {count} 个 GT",
        "en": " · {count} GT flags outside the range excluded",
        "ja": " · 区間外の GT {count}件は除外",
    },
    "compare.tp": {"zh": "TP ✓", "en": "TP ✓", "ja": "TP ✓"},
    "compare.fn": {
        "zh": "FN ✗（漏检）",
        "en": "FN ✗ (detector missed it)",
        "ja": "FN ✗ (ロジックが見逃し)",
    },
    "compare.no_gt": {
        "zh": "<span style='color:gray'>此区间没有 GT 标记 — 观看视频时，"
              "按 <b>F</b> 标记“此处应该提取画面”，随后即可计算精确率和召回率"
              "。</span>",
        "en": "<span style='color:gray'>No GT flags in this range — watch the video and "
              "press <b>F</b> to mark “this had to be extracted”; precision and recall "
              "appear from then on.</span>",
        "ja": "<span style='color:gray'>この区間に GT フラグがありません — 動画を見ながら "
              "<b>F</b> で「ここは抽出されるべきだった」を記録すると、そこから "
              "precision・recall が算出されます。</span>",
    },
    "compare.fp_list": {
        "zh": "<b>没有 GT 的检测（疑似误检）{count} 个：</b>{shown}{more}",
        "en": "<b>Detections with no GT (FP candidates), {count}:</b> {shown}{more}",
        "ja": "<b>GT のない検出(FP 候補) {count}件:</b> {shown}{more}",
    },
    "compare.fp_more": {
        "zh": "，另有 {count} 个", "en": " and {count} more", "ja": " ほか {count}件",
    },
    "compare.fp_none": {
        "zh": "没有 GT 的检测：无",
        "en": "Detections with no GT: none",
        "ja": "GT のない検出: なし",
    },
    "compare.exported": {
        "zh": " &nbsp;<span style='color:#5a5'>→ 已保存 {name}</span>",
        "en": " &nbsp;<span style='color:#5a5'>→ saved {name}</span>",
        "ja": " &nbsp;<span style='color:#5a5'>→ {name} を保存しました</span>",
    },

    # 时间线轨道刻度。
    "lane.frames": {"zh": "帧", "en": "frames", "ja": "フレーム"},
    "lane.rejected": {"zh": "淘汰", "en": "rejected", "ja": "却下"},
    "lane.requested": {"zh": "按需", "en": "requested", "ja": "指定"},
    "lane.screens": {"zh": "画面", "en": "screens", "ja": "画面"},
    "lane.stt": {"zh": "STT", "en": "STT", "ja": "STT"},
    "lane.flags": {"zh": "标记", "en": "flags", "ja": "フラグ"},
    "lane.anchor": {"zh": "anchor diff", "en": "anchor diff", "ja": "anchor diff"},
    "lane.rate": {"zh": "瞬时变化率", "en": "change rate", "ja": "瞬間変化率"},
    "lane.area": {"zh": "切换面积", "en": "cut area", "ja": "カット面積"},

    # 时间线工具。
    "tool.scrub": {"zh": "▶ 拖动定位", "en": "▶ Scrub", "ja": "▶ スクラブ"},
    "tool.scrub.hint": {
        "zh": "拖动：实时移动播放位置；点击：跳转到该时间点",
        "en": "Drag = move the playhead live · Click = jump to that instant",
        "ja": "ドラッグ = 再生位置をリアルタイム移動 · クリック = その時刻へジャンプ",
    },
    "tool.pan": {"zh": "✋ 平移", "en": "✋ Pan", "ja": "✋ 移動"},
    "tool.pan.hint": {
        "zh": "拖动：上下左右平移；右键拖动：调整坐标轴比例",
        "en": "Drag = pan in any direction · Right-drag = scale the axes",
        "ja": "ドラッグ = 上下左右に移動 · 右ドラッグ = 軸の倍率",
    },
    "tool.zoom": {"zh": "🔍 缩放", "en": "🔍 Zoom", "ja": "🔍 拡大"},
    "tool.zoom.hint": {
        "zh": "拖动：放大框选区域；右键拖动：调整坐标轴比例",
        "en": "Drag = zoom to the rectangle · Right-drag = scale the axes",
        "ja": "ドラッグ = 矩形の範囲に拡大 · 右ドラッグ = 軸の倍率",
    },
    "tool.common_hint": {
        "zh": "滚轮缩放；按住 Space 拖动可临时平移",
        "en": "Wheel = zoom · Hold Space + drag = temporary pan",
        "ja": "ホイール = 拡大・縮小 · Space 長押し+ドラッグ = 一時移動",
    },
    "tool.space_held": {
        "zh": " · 正按住 Space", "en": " · Space held", "ja": " · Space 長押し中",
    },
    "tool.button": {"zh": "{label} ({accel})", "en": "{label} ({accel})",
                    "ja": "{label} ({accel})"},

    # 时间线工具栏与读数。
    "timeline.zoom": {"zh": "倍率", "en": "Zoom", "ja": "倍率"},
    "timeline.zoom_out": {"zh": "缩小", "en": "Zoom out", "ja": "縮小"},
    "timeline.zoom_in": {"zh": "放大", "en": "Zoom in", "ja": "拡大"},
    "timeline.fit_all": {"zh": "全景", "en": "Fit all", "ja": "全体表示"},
    "timeline.zoom_slider_tip": {
        "zh": "全景 ↔ 最大放大",
        "en": "Fit all ↔ maximum zoom",
        "ja": "全体表示 ↔ 最大拡大",
    },
    "timeline.axis_time": {"zh": "时间（秒）", "en": "time (s)", "ja": "時間(秒)"},
    "timeline.readout_idle": {
        "zh": "悬停时在此显示对应时间点的内容",
        "en": "Hover the graph to read what is at that instant",
        "ja": "グラフにマウスを乗せると、その時刻の内容がここに出ます",
    },
    "timeline.out_of_range": {
        "zh": "超出视频范围", "en": "Outside the video", "ja": "動画の範囲外",
    },
    "timeline.hover_frame": {
        "zh": "帧 #{index} t={time} · {sources}",
        "en": "frame #{index} t={time} · {sources}",
        "ja": "フレーム #{index} t={time} · {sources}",
    },
    "timeline.hover_signals": {
        "zh": "<span style='color:#6af'>anchor {anchor:.4f}</span>{anchor_mark} · "
              "<span style='color:#fa6'>瞬时 {rate:.6f}</span>{rate_mark} · "
              "<span style='color:#b8f'>面积 {area:.4f}</span>{area_mark}",
        "en": "<span style='color:#6af'>anchor {anchor:.4f}</span>{anchor_mark} · "
              "<span style='color:#fa6'>rate {rate:.6f}</span>{rate_mark} · "
              "<span style='color:#b8f'>area {area:.4f}</span>{area_mark}",
        "ja": "<span style='color:#6af'>anchor {anchor:.4f}</span>{anchor_mark} · "
              "<span style='color:#fa6'>瞬間 {rate:.6f}</span>{rate_mark} · "
              "<span style='color:#b8f'>面積 {area:.4f}</span>{area_mark}",
    },

    # 时间线图例。
    "timeline.legend_check": {
        "zh": "<span style='color:#888'>勾选：纳入 ↓/↑ 遍历及点击吸附</span>",
        "en": "<span style='color:#888'>Checked = swept by ↓/↑ and snapped to on click"
              "</span>",
        "ja": "<span style='color:#888'>チェック = ↓/↑ の巡回・クリック吸着の対象</span>",
    },
    "timeline.legend_frames": {
        "zh": "<b>保留帧 {count}</b>",
        "en": "<b>Frames kept {count}</b>",
        "ja": "<b>採用フレーム {count}</b>",
    },
    "timeline.legend_source": {
        "zh": "&nbsp;{swatch} {label} {count}",
        "en": "&nbsp;{swatch} {label} {count}",
        "ja": "&nbsp;{swatch} {label} {count}",
    },
    "timeline.legend_multi": {
        "zh": "&nbsp;<span style='color:#eee'>▭</span> 白色边框：多种检测依据",
        "en": "&nbsp;<span style='color:#eee'>▭</span> white border = multiple sources",
        "ja": "&nbsp;<span style='color:#eee'>▭</span> 白枠 = 複合根拠",
    },
    "timeline.kind_item": {
        "zh": "{glyph} {label} {count}{extra}",
        "en": "{glyph} {label} {count}{extra}",
        "ja": "{glyph} {label} {count}{extra}",
    },
    "timeline.kind_hidden": {"zh": " · 已隐藏（R）", "en": " · hidden (R)", "ja": " · 非表示(R)"},
    "timeline.kind_need_at": {
        "zh": " · frame --at", "en": " · frame --at", "ja": " · frame --at",
    },
    "timeline.kind_need_flag": {
        "zh": " · 按 F 标注", "en": " · press F", "ja": " · F で記録",
    },
    "timeline.legend_gt": {
        "zh": "<span style='color:#888'>GT 标记是人工标注的“此处应该提取画面”。"
              "按 F 添加/取消，Shift 点击 ▼ 删除，按 G 跳转。⑥ 对比报告与检测结果"
              "对比，计算召回率和精确率。</span>",
        "en": "<span style='color:#888'>GT flag = a human marking “this had to be"
              " extracted”. F adds/undoes, ⇧-click a ▼ deletes, G jumps. The ⑥ compare"
              " report scores recall and precision against the detector.</span>",
        "ja": "<span style='color:#888'>GT フラグ = 「ここは抽出されるべきだった」という"
              "人間の正解。F で追加/取消、▼ を ⇧クリックで削除、G で移動。⑥ 比較レポートが"
              "検出と突き合わせて recall・precision を算出する。</span>",
    },
    "timeline.legend_transition": {
        "zh": "<span style='color:#888'>切换开始：anchor diff <b>或</b>切换面积"
              "超过阈值。随后瞬时变化率降低时触发截帧。</span>",
        "en": "<span style='color:#888'>A transition starts when anchor diff <b>or</b>"
              " cut area crosses its baseline. It triggers once the change rate settles"
              " down afterwards.</span>",
        "ja": "<span style='color:#888'>遷移の開始 = anchor diff <b>または</b> カット面積が"
              "基準を超えたとき。その後、瞬間変化率が収まるとトリガー。</span>",
    },
    "timeline.legend_anchor": {
        "zh": "{swatch} anchor diff（与锚帧的差异）",
        "en": "{swatch} anchor diff (distance from the anchor)",
        "ja": "{swatch} anchor diff (アンカーとの距離)",
    },
    "timeline.legend_anchor_thr": {
        "zh": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> <b>超过</b> {value} 时开始切换",
        "en": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> <b>above</b> {value} = "
              "transition starts",
        "ja": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> {value} を<b>超えると</b>遷移開始",
    },
    "timeline.legend_rate": {
        "zh": "{swatch} 瞬时变化率（相对上一帧）",
        "en": "{swatch} change rate (against the previous frame)",
        "ja": "{swatch} 瞬間変化率 (直前フレーム比)",
    },
    "timeline.legend_rate_thr": {
        "zh": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> <b>低于</b> {value} 时"
              "触发截帧",
        "en": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> <b>below</b> {value} = "
              "triggers",
        "ja": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> {value} を<b>下回ると</b>"
              "トリガー",
    },
    "timeline.legend_area": {
        "zh": "{swatch} 切换面积（显著变化像素比例）",
        "en": "{swatch} cut area (share of pixels that changed abruptly)",
        "ja": "{swatch} カット面積 (急変したピクセルの割合)",
    },
    "timeline.legend_area_thr": {
        "zh": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> <b>超过</b> {value} 时判定切镜",
        "en": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> <b>above</b> {value} = a cut",
        "ja": "&nbsp;&nbsp;<span style='color:#f55'>┈</span> {value} を<b>超えると</b>カット",
    },
    "timeline.no_series": {
        "zh": "<span style='color:#777'>没有 detect_signals.npz — 不显示变化信号</span>",
        "en": "<span style='color:#777'>No detect_signals.npz — change signals hidden"
              "</span>",
        "ja": "<span style='color:#777'>detect_signals.npz がありません — 変化量は非表示"
              "</span>",
    },

    # 图表标签。
    "timeline.thr_anchor": {
        "zh": "{value} ↑ 超过时", "en": "{value} ↑ above", "ja": "{value} ↑ 超過",
    },
    "timeline.thr_rate": {
        "zh": "{value} ↓ 低于时", "en": "{value} ↓ below", "ja": "{value} ↓ 下回る",
    },
    "timeline.thr_area": {
        "zh": "{value} ↑ 超过时切镜", "en": "{value} ↑ above = cut", "ja": "{value} ↑ 超過でカット",
    },
    "timeline.flag_tip": {
        "zh": "GT {clock}{note}（Shift 点击删除）",
        "en": "GT {clock}{note}  (⇧-click = delete)",
        "ja": "GT {clock}{note}  (⇧クリック = 削除)",
    },
    "timeline.rejected_tip": {
        "zh": "t={time} {reason}", "en": "t={time} {reason}", "ja": "t={time} {reason}",
    },
    "timeline.jumped": {
        "zh": "<span style='color:#8cf'>▸ {description}</span>",
        "en": "<span style='color:#8cf'>▸ {description}</span>",
        "ja": "<span style='color:#8cf'>▸ {description}</span>",
    },
}
