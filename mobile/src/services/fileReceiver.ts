import { NativeModules, PermissionsAndroid, Platform } from "react-native";
import { File, Paths } from "expo-file-system";
import { CoreApiClient, PendingTransfer } from "./api";

export const FROM_PC_FOLDER_NAME = "From Pc";
export const FROM_PC_DISPLAY_FOLDER = "Internal Storage/From Pc";

interface CorePublicStorageNative {
  hasAllFilesAccess(): Promise<boolean>;
  requestAllFilesAccess(): Promise<boolean>;
  saveFileToFromPc(
    sourcePath: string,
    filename: string,
    mimeType?: string | null,
    folderName?: string | null
  ): Promise<{
    ok: boolean;
    path: string;
    folderDisplay: string;
    displayPath: string;
    filename: string;
    usedFallback: boolean;
    needsAllFilesAccess: boolean;
  }>;
  moveFallbackFilesToFromPc(folderName?: string | null): Promise<number>;
}

const CorePublicStorage = NativeModules.CorePublicStorage as
  | CorePublicStorageNative
  | undefined;

export interface ReceivedFileResult {
  ok: boolean;
  filename: string;
  destination: string;
  error?: string;
  savedPath?: string;
  needsAllFilesAccess?: boolean;
  usedFallback?: boolean;
}

export type IncomingFileCallback = (result: ReceivedFileResult) => void;

const listeners: Set<IncomingFileCallback> = new Set();

export function onIncomingFileReceived(callback: IncomingFileCallback): () => void {
  listeners.add(callback);
  return () => {
    listeners.delete(callback);
  };
}

function notifyListeners(result: ReceivedFileResult) {
  listeners.forEach((cb) => {
    try {
      cb(result);
    } catch {}
  });
}

export function sanitizeFilename(name: string): string {
  const cleaned = (name || "file")
    .replace(/[\\/:*?"<>|]/g, "_")
    .trim();
  return cleaned || `file_${Date.now()}`;
}

export function normalizeFileUri(uri: string): string {
  return uri.startsWith("file:///") ? uri : uri.replace(/^file:\/*/, "file:///");
}

export async function hasAllFilesStorageAccess(): Promise<boolean> {
  if (Platform.OS !== "android") return false;
  if (!CorePublicStorage?.hasAllFilesAccess) return false;
  try {
    return await CorePublicStorage.hasAllFilesAccess();
  } catch {
    return false;
  }
}

export async function requestAllFilesStorageAccess(): Promise<boolean> {
  if (Platform.OS !== "android") return false;
  if (typeof Platform.Version === "number" && Platform.Version < 30) {
    try {
      const granted = await PermissionsAndroid.request(
        PermissionsAndroid.PERMISSIONS.WRITE_EXTERNAL_STORAGE
      );
      return granted === PermissionsAndroid.RESULTS.GRANTED;
    } catch {
      return false;
    }
  }
  if (!CorePublicStorage?.requestAllFilesAccess) return false;
  try {
    return await CorePublicStorage.requestAllFilesAccess();
  } catch {
    return false;
  }
}

export async function moveFallbackFilesToFromPc(): Promise<number> {
  if (Platform.OS !== "android") return 0;
  if (!CorePublicStorage?.moveFallbackFilesToFromPc) return 0;
  try {
    return await CorePublicStorage.moveFallbackFilesToFromPc(FROM_PC_FOLDER_NAME);
  } catch {
    return 0;
  }
}

export async function saveLocalFileToFromPc(
  localFile: File,
  safeName: string,
  mimeType?: string
): Promise<{
  ok: boolean;
  path: string;
  folderDisplay: string;
  displayPath: string;
  filename: string;
  usedFallback: boolean;
  needsAllFilesAccess: boolean;
}> {
  if (!CorePublicStorage?.saveFileToFromPc) {
    throw new Error("Native public storage module is unavailable in this build");
  }
  const saved = await CorePublicStorage.saveFileToFromPc(
    localFile.uri,
    safeName,
    mimeType || "application/octet-stream",
    FROM_PC_FOLDER_NAME
  );
  try {
    localFile.delete();
  } catch {}
  return saved;
}

export async function processIncomingTransfer(
  transfer: PendingTransfer,
  ip: string,
  port: string,
  token: string
): Promise<ReceivedFileResult> {
  const baseUrl = CoreApiClient.buildBaseUrl(ip, port);
  const downloadUrl = `${baseUrl}${transfer.download_url}?token=${encodeURIComponent(token.trim())}`;

  if (Platform.OS === "web" && typeof document !== "undefined") {
    try {
      const a = document.createElement("a");
      a.href = downloadUrl;
      a.download = transfer.filename;
      a.click();
      await CoreApiClient.acknowledgeTransfer(ip, port, token, transfer.transfer_id);
      const res: ReceivedFileResult = {
        ok: true,
        filename: transfer.filename,
        destination: "Browser Downloads",
      };
      notifyListeners(res);
      return res;
    } catch (err: any) {
      const res: ReceivedFileResult = {
        ok: false,
        filename: transfer.filename,
        destination: "Browser",
        error: err?.message,
      };
      notifyListeners(res);
      return res;
    }
  }

  try {
    const safeName = sanitizeFilename(transfer.filename);
    const cacheTarget = new File(Paths.cache, safeName);
    const downloaded = await File.downloadFileAsync(downloadUrl, cacheTarget, {
      idempotent: true,
      headers: CoreApiClient.authOnlyHeaders(token),
    });
    const localFile = new File(normalizeFileUri(downloaded.uri));

    if (!localFile.exists || (transfer.file_size > 0 && (localFile.size ?? 0) === 0)) {
      throw new Error("Downloaded file is empty or missing");
    }

    const saved = await saveLocalFileToFromPc(localFile, safeName, transfer.mime_type);

    await CoreApiClient.acknowledgeTransfer(ip, port, token, transfer.transfer_id);

    const res: ReceivedFileResult = {
      ok: true,
      filename: saved.filename || transfer.filename,
      destination: saved.folderDisplay,
      savedPath: saved.path,
      usedFallback: saved.usedFallback,
      needsAllFilesAccess: saved.needsAllFilesAccess,
    };
    notifyListeners(res);
    return res;
  } catch (err: any) {
    const res: ReceivedFileResult = {
      ok: false,
      filename: transfer.filename,
      destination: "Failed",
      error: err?.message || "Download failed",
    };
    notifyListeners(res);
    return res;
  }
}

export async function checkAndFetchPendingTransfers(
  ip: string,
  port: string,
  token: string
): Promise<ReceivedFileResult[]> {
  try {
    const pending = await CoreApiClient.getPendingTransfers(ip, port, token);
    const results: ReceivedFileResult[] = [];
    for (const item of pending) {
      const result = await processIncomingTransfer(item, ip, port, token);
      results.push(result);
    }
    return results;
  } catch {
    return [];
  }
}
