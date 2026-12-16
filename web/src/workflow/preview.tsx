import { createRoot } from "react-dom/client";
import "../styles/tokens.css";
import "../styles/base.css";
import { WorkflowStudio } from "./WorkflowStudio";

createRoot(document.getElementById("root")!).render(<WorkflowStudio/>);
