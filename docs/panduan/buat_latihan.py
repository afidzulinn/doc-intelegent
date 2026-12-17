"""Buat PDF latihan sintetis dengan satu halaman teks dan satu halaman vektor."""
from pathlib import Path

import pymupdf as pdf

INK = (0.065, 0.13, 0.23)
BLUE = (0.1, 0.28, 0.78)


def label(page, y, text, size=14, font="helv", color=INK):
    end = 58 + pdf.get_text_length(text, fontname=font, fontsize=size)
    if end > 550:
        raise ValueError("Teks latihan melewati batas halaman.")
    page.insert_text((58, y), text, fontname=font, fontsize=size, color=color)


def layout(page, index, title):
    label(page, 72, "DocIntel     /     LATIHAN OPERATOR", 12, "hebo", BLUE)
    page.draw_line((58, 94), (537, 94), color=BLUE, width=1.5)
    label(page, 153, title, 25, "hebo")
    page.draw_line((58, 760), (537, 760), color=BLUE, width=0.8)
    label(page, 788, f"DATA SINTETIS      /      TIDAK UNTUK TRANSAKSI      /      {index} DARI 2", 11, "hebo", BLUE)


def build():
    with pdf.open() as document:
        first = document.new_page(width=595, height=842)
        layout(first, 1, "Permintaan perlengkapan")
        label(first, 223, "Departemen: Operasi", 18, "hebo")
        label(first, 267, "Keperluan: Penataan arsip")
        label(first, 333, "Tim meminta dua kotak arsip untuk ruang penyimpanan.")
        label(first, 364, "Periksa jumlah barang pada lembar penerimaan terlampir.")
        label(first, 445, "Catatan untuk latihan", 15, "hebo")
        label(first, 478, "Gunakan kedua halaman untuk memeriksa jalur pembacaan.")
        label(first, 508, "Bandingkan jumlah yang diminta dengan jumlah yang diterima.")
        # Convert only the synthetic second page to vector outlines. No raster file is written.
        with pdf.open() as source:
            second = source.new_page(width=595, height=842)
            layout(second, 2, "Bukti penerimaan")
            label(second, 223, "Perlengkapan arsip", 18, "hebo")
            label(second, 290, "Dua kotak arsip telah diterima oleh tim Operasi.")
            label(second, 336, "Kondisi barang baik dan jumlahnya sesuai.")
            label(second, 382, "Simpan kotak di ruang penyimpanan.")
            svg = second.get_svg_image(text_as_path=True)
            with pdf.open(stream=svg.encode(), filetype="svg") as vector:
                with pdf.open(stream=vector.convert_to_pdf(), filetype="pdf") as curves:
                    document.insert_pdf(curves)
        assert document[0].get_text().strip() and not document[1].get_text().strip()
        assert all(not page.get_images() for page in document)
        document.set_metadata({"title": "Latihan DocIntel | Permintaan dan bukti penerimaan"})
        document.save(Path(__file__).with_name("latihan-docintel.pdf"), garbage=4, deflate=True, no_new_id=True)


if __name__ == "__main__":
    build()
