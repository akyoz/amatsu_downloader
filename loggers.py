import logging

class YtdlpLogger:
    """yt-dlp用のロガーで、メッセージをGUIのキューに送信します。"""
    def __init__(self, callback):
        self.callback = callback

    def debug(self, msg):
        """yt-dlpのデバッグメッセージをフィルタリングしてGUIに送信します。"""
        # --debug オプションが指定されている場合、コンソールにデバッグログを出力します。
        logging.debug(f"YTDLP: {msg}")

        # '[download]'で始まる進捗メッセージはprogress_hookで処理するため除外します。
        if msg.startswith('[download]'):
            return
        # '[debug]'で始まる詳細すぎるメッセージも、UIが乱れるため一旦除外します。
        if msg.startswith('[debug] '):
            return
        # それ以外のメッセージ（例: '[vimeo]'などエクストラクタのログ）は原因究明に役立つため表示します。
        self.callback({'type': 'message', 'text': msg})

    def warning(self, msg):
        # コンソールに警告ログを出力します。
        logging.warning(f"YTDLP-WARN: {msg}")
        self.callback({'type': 'message', 'text': f"YTDLP-WARN: {msg}"})

    def error(self, msg):
        # コンソールにエラーログを出力します。
        logging.error(f"YTDLP-ERROR: {msg}")
        self.callback({'type': 'error', 'text': f"YTDLP-ERROR: {msg}"})