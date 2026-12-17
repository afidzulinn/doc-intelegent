// Keep the four pickers in sync. The API checks the file contents independently.
const formats = [
  ["PDF", "application/pdf", ".pdf"],
  ["JPG", "image/jpeg", ".jpg", ".jpeg"],
  ["PNG", "image/png", ".png"],
  ["WebP", "image/webp", ".webp"],
  ["TIFF", "image/tiff", ".tif", ".tiff"],
  ["DOCX", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"],
  ["XLSX", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"],
];

export const UPLOAD_ACCEPT = formats.flatMap(([, ...values]) => values).join(",");
export const UPLOAD_FORMATS = formats.map(([name]) => name).join(", ");
