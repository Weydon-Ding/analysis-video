## HTML 译文

翻译是解析后的独立步骤。Agent 或其他工具生成译文，analysis-video 只校验并加载到 HTML，不调用翻译服务、不改原始转录、不影响 review。

将译文放在分析根目录的 `translations/<语言>.json`，如 `translations/zh-CN.json`，然后执行 `analysis-video report <分析目录> --run <单元名>`。多单元逐个导出，不必重新解析。自动解析和补帧后的报告刷新也会读取该目录。

页面有有效译文时直接双语显示：优先使用 zh-CN，否则使用目录中的第一种语言。图文时间线展示译文与原文，画面导航优先显示译文，播放时间戳不变。译文内嵌到 HTML，可离线阅读。

report 的 JSON 返回 translations（各语言已翻译段落数和当前单元总段落数）及 translation_warnings，Agent 可据此核对结果，不必读取 HTML。

### 文件格式

```json
{
  "schema": "video-translation@1",
  "language": "zh-CN",
  "source_sha256": "转录段落列表的 SHA-256",
  "segments": [
    {"id": 0, "start": 0.4, "end": 2.7,
     "source": "This clip was drawn by a script.",
     "text": "这段视频由脚本绘制。"}
  ]
}
```

`id` 是完整 `transcript.json` 中 segments 的零起始索引，不是单元内的序号。`source`、`start`、`end` 须与对应原段落一致，不能通过修改这些字段“修复”过期译文。`text` 为译文；空白或缺失的段落仍显示原文，并明确标为未翻译。重复或越界 id、非字符串 text 等会拒绝该文件。

`source_sha256` 的计算约定：取完整转录的 segments，依次构造 `[float(start), float(end), text]` 列表，以 `json.dumps(..., ensure_ascii=False, separators=(",", ":"), allow_nan=False)` 序列化，UTF-8 编码后计算 SHA-256 十六进制值。不得只对当前时间范围计算。

语言代码可使用 `zh-CN`、`en` 等，文件名必须与 language 一致。文件采用 UTF-8。译文作为文本显示，HTML 标签不会执行。

### 不完整与过期

- 部分翻译的覆盖数量由 report 返回，页面中缺少的译文回退到原文。
- 原文或时间戳变化后，整个文件的指纹不匹配，HTML 提示译文过期并使用原文，不让旧译文错配到新段落。
- 坏文件只影响对应语言，其他译文和原文仍可查看，不阻塞解析和 review。
- 更新或删除译文后需重新运行 report；已导出的 HTML 是快照，不会自动读取磁盘上的更新。
- 只改变截图参数不改变转录指纹，译文仍可复用。translations 位于 runs 外，重建单元或 clean 不会删除它。

当前翻译对象是对白，截图中的文字保持原图。译文质量由生成者核对，格式校验不代表翻译正确。
