# ADR-0002：转写引擎在独立进程中运行

- 状态：已接受
- 日期：2026-10-31
- 背景：faster-whisper 加载模型占用大量内存，CPU/GPU 推理可能崩溃或阻塞；Qt 主线程不能等待长任务。
- 备选：
  1. 直接在 GUI 线程转写：必然卡死，淘汰。
  2. 普通工作线程：模型崩溃可能带走应用；GIL/内存压力。
  3. 独立 Python 进程，JSON 作业/结果 + stdout 进度行：隔离崩溃，可超时/取消，易替换为云引擎。
- 决定：采用 3。`SubprocessTranscriptionEngine` 生成临时 job，`workers/transcribe_worker.py` 执行，父进程解析进度并读取原子结果文件；取消时终止子进程。
- 影响：
  - 隔离模型崩溃和内存；可通过 `sys.executable --transcribe-worker` 支持 PyInstaller。
  - 每次任务多一次进程启动/模型加载开销；可用后续 daemon worker 优化。
  - 需要严格的进程超时、输出解析和清理逻辑。
