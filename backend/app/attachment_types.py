"""Allowlisted attachment formats. Content is checked before it reaches storage."""
import io
import re
import zipfile
from pathlib import PurePosixPath
from xml.etree import ElementTree
from zlib import crc32

from app.accounts import AccountError

TEXT_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
PDF_END = re.compile(rb'startxref\s+(\d+)\s+%%EOF\s*$')


def text_file(data):
    return not TEXT_CONTROL.search(data.decode('utf-8-sig'))


def pdf_file(data):
    end = PDF_END.search(data[-2048:])
    if not re.match(rb'%PDF-[12]\.\d(?:\r|\n)', data) or not end:
        return False
    if len(end[1]) > 12:
        return False
    xref = int(end[1])
    return 0 < xref < len(data) and (data[xref:xref + 4] == b'xref' or
                                     re.match(rb'\d+\s+\d+\s+obj\b', data[xref:xref + 64]) is not None)


def png_file(data):
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        return False
    position = 8
    image_data = False
    while position + 12 <= len(data):
        size = int.from_bytes(data[position:position + 4], 'big')
        kind = data[position + 4:position + 8]
        end = position + 8 + size
        if end + 4 > len(data) or crc32(data[position + 4:end]) != int.from_bytes(data[end:end + 4], 'big'):
            return False
        if position == 8 and (kind != b'IHDR' or size != 13 or not all(
                int.from_bytes(data[index:index + 4], 'big') for index in (16, 20))):
            return False
        if kind == b'IDAT' and size:
            image_data = True
        if kind == b'IEND':
            return image_data and size == 0 and end + 4 == len(data)
        position = end + 4
    return False


def jpeg_file(data):
    if not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
        return False
    position, frame = 2, False
    while position + 4 < len(data):
        if data[position] != 255:
            return False
        while position + 1 < len(data) and data[position + 1] == 255:
            position += 1
        marker = data[position + 1]
        size = int.from_bytes(data[position + 2:position + 4], 'big')
        end = position + 2 + size
        if size < 2 or end > len(data) - 2:
            return False
        if marker in {0xC0, 0xC1, 0xC2}:
            frame = size >= 8 and data[position + 5:position + 7] != b'\x00\x00' and data[position + 7:position + 9] != b'\x00\x00'
        if marker == 0xDA:
            return frame and size >= 6 and end < len(data) - 2
        position = end
    return False


def docx_file(data):
    if not data.startswith(b'PK\x03\x04'):
        return False
    required = {'[Content_Types].xml': 'Types', 'word/document.xml': 'document'}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        items = archive.infolist()
        names = set(archive.namelist())
        if len(items) > 1024 or len(items) != len(names) or not required.keys() <= names:
            return False
        if sum(item.file_size for item in items) > 50 * 1024 * 1024:
            return False
        for item in items:
            path = PurePosixPath(item.filename)
            if (path.is_absolute() or '..' in path.parts or '\\' in item.filename or ':' in item.filename or
                    item.flag_bits & 1 or 'vbaproject' in item.filename.lower()):
                return False
        for name, root in required.items():
            if archive.getinfo(name).file_size > 10 * 1024 * 1024:
                return False
            xml = archive.read(name).decode('utf-8-sig')
            if '<!DOCTYPE' in xml.upper():
                return False
            document = ElementTree.fromstring(xml)
            if document.tag.rsplit('}', 1)[-1] != root:
                return False
            if name == '[Content_Types].xml' and not any(part.attrib.get('PartName') == '/word/document.xml' and
                   part.attrib.get('ContentType') == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'
                   for part in document):
                return False
    return True


FORMATS = {
    '.txt': ('text/plain', text_file), '.pdf': ('application/pdf', pdf_file),
    '.png': ('image/png', png_file), '.jpg': ('image/jpeg', jpeg_file), '.jpeg': ('image/jpeg', jpeg_file),
    '.docx': ('application/vnd.openxmlformats-officedocument.wordprocessingml.document', docx_file),
}


def validated_mime(name, data):
    supported = FORMATS.get(PurePosixPath(name).suffix.lower())
    if not supported:
        raise AccountError(415, 'UNSUPPORTED_FILE_TYPE', 'Допустимые типы файлов: PDF, PNG, JPEG, DOCX и TXT (UTF-8).')
    mime, check = supported
    try:
        valid = check(data)
    except (ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile, ElementTree.ParseError):
        valid = False
    if not valid:
        raise AccountError(422, 'FILE_CONTENT_INVALID', 'Содержимое файла не соответствует его формату.')
    return mime
