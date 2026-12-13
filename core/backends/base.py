import os
import tempfile


class ConversionBackend:
    """文件转 PDF 后端接口。

    所有后端都实现统一入口::

        output_path = backend.convert_to_pdf(input_path)

    需要把临时文件放到指定目录时，可传入 ``output_dir``。
    """

    name = ''
    label = ''
    SUPPORTED = frozenset()

    def can_convert(self, filepath):
        ext = os.path.splitext(filepath)[1].lower()
        return ext == '.pdf' or ext in self.SUPPORTED

    def is_available(self):
        """桥接工具是否就绪（能不能真的转换）。"""
        return False

    def suite_installed(self):
        """对应的办公套件装了没有（和桥接工具是两回事）。"""
        return False

    def unavailable_reason(self):
        return '后端不可用'

    def convert_to_pdf(self, input_path, output_dir=None):
        raise NotImplementedError

    def convert_to_pdfs(self, input_paths, output_dir=None):
        """批量转换的默认实现：逐个调用单文件转换。

        返回与输入等长的 ``[(输出路径或 None, 错误信息), ...]``。
        支持批量的后端（如 WPS 复用 RPC 会话）会覆盖这个方法。
        """
        results = []
        for input_path in input_paths:
            if os.path.splitext(input_path)[1].lower() == '.pdf':
                results.append((os.path.abspath(input_path), ''))
                continue
            try:
                results.append((self.convert_to_pdf(input_path, output_dir),
                                ''))
            except Exception as exc:
                results.append((None, str(exc)))
        return results

    def convert_to_docx(self, input_path, output_dir=None):
        """把旧版 .doc 另存为 .docx（读取 Word 表格用）。

        后端不支持时抛 NotImplementedError，由上层给出提示。
        """
        raise NotImplementedError

    @staticmethod
    def build_output_path(input_path, output_dir=None, ext='.pdf'):
        if output_dir is None:
            output_dir = tempfile.mkdtemp(prefix='pdf_edit_')
        os.makedirs(output_dir, exist_ok=True)

        base = os.path.splitext(os.path.basename(input_path))[0]
        output_path = os.path.join(output_dir, base + ext)
        index = 1
        while os.path.exists(output_path):
            output_path = os.path.join(
                output_dir, '{}_{}{}'.format(base, index, ext))
            index += 1
        return output_path
