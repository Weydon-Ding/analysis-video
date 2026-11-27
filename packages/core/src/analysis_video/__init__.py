from importlib.metadata import PackageNotFoundError, version

# 版本以 pyproject.toml 为唯一来源，从安装元数据读取，避免重复声明漂移。
try:
    __version__ = version("analysis-video")
except PackageNotFoundError:
    __version__ = "0.0.0+dev"

# 产物格式版本由 manifest 写入，每次读取都通过 _require_schema 验证。
#
# @1→@2：split.outputs 增加 subtitles，transcript.json 增加 source；缺少字段的旧目录必须作为输入错误拒绝，避免运行时 KeyError。
# state@2→@3：transcribe.outputs 增加 language、target_language、language_mismatch，供 --sub-lang 和缓存复用比较。缺失这些字段必须返回退出码 2，而不是内部错误 1；metadata 的格式未变，仍保持 @2。
# state@3→@4：不再生成 audio.wav，split.outputs.audio 改为 has_audio。旧目录缺少新字段，必须在入口拒绝。
# metadata@2→@3：新增 images 区块，记录阅读副本位置、数量和成本。context.render 不使用缺省回退，因此旧元数据必须拒绝。两个版本各自反映对应文件的格式变化，不能无理由一起升级。
METADATA_SCHEMA = "analysis-video/metadata@3"
STATE_SCHEMA = "analysis-video/state@4"
