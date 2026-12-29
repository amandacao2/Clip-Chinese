import { useNavigate } from "react-router-dom";
import { UploadDropzone } from "@/components/UploadDropzone";

export function UploadPage() {
  const navigate = useNavigate();
  return (
    <div className="mx-auto flex min-h-[calc(100dvh-8rem)] max-w-xl flex-col justify-center pb-8">
      <h1 className="text-center text-3xl font-semibold tracking-tight">Upload a Mandarin clip</h1>
      <p className="mt-2 mb-8 text-center text-slate-500">
        Get its transcript, pinyin, translations and flashcards.
      </p>
      <UploadDropzone
        onUploaded={(r) => {
          void navigate(r.clips.length > 1 ? "/clips" : `/clips/${r.clip.id}`);
        }}
      />
    </div>
  );
}
