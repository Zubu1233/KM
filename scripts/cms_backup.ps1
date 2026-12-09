[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Protect', 'Unprotect', 'Validate')]
    [string] $Mode,

    [Parameter(Mandatory = $true)]
    [string] $InputPath,

    [Parameter(Mandatory = $false)]
    [string] $OutputPath,

    [Parameter(Mandatory = $false)]
    [string] $CertificatePath
)

$ErrorActionPreference = 'Stop'
$createdOutput = $false

$sourceCode = @'
using System;
using System.IO;
using System.Text;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Runtime.InteropServices;

public static class KmAuthenticatedBackup
{
    private const int ChunkBytes = 1024 * 1024;
    private const int TagBytes = 16;
    private static readonly byte[] Magic = Encoding.ASCII.GetBytes("KMGCM001");
    private const string AesAlgorithm = "AES";
    private const string GcmMode = "ChainingModeGCM";

    [StructLayout(LayoutKind.Sequential)]
    private struct AuthInfo
    {
        public int cbSize;
        public int dwInfoVersion;
        public IntPtr pbNonce;
        public int cbNonce;
        public IntPtr pbAuthData;
        public int cbAuthData;
        public IntPtr pbTag;
        public int cbTag;
        public IntPtr pbMacContext;
        public int cbMacContext;
        public int cbAAD;
        public long cbData;
        public int dwFlags;
    }

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    private static extern int BCryptOpenAlgorithmProvider(out IntPtr algorithm, string id, string implementation, int flags);
    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    private static extern int BCryptSetProperty(IntPtr handle, string property, byte[] input, int inputBytes, int flags);
    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    private static extern int BCryptGetProperty(IntPtr handle, string property, byte[] output, int outputBytes, out int resultBytes, int flags);
    [DllImport("bcrypt.dll")]
    private static extern int BCryptGenerateSymmetricKey(IntPtr algorithm, out IntPtr key, byte[] keyObject, int keyObjectBytes, byte[] secret, int secretBytes, int flags);
    [DllImport("bcrypt.dll")]
    private static extern int BCryptEncrypt(IntPtr key, IntPtr input, int inputBytes, ref AuthInfo auth, IntPtr iv, int ivBytes, IntPtr output, int outputBytes, out int resultBytes, int flags);
    [DllImport("bcrypt.dll")]
    private static extern int BCryptDecrypt(IntPtr key, IntPtr input, int inputBytes, ref AuthInfo auth, IntPtr iv, int ivBytes, IntPtr output, int outputBytes, out int resultBytes, int flags);
    [DllImport("bcrypt.dll")]
    private static extern int BCryptDestroyKey(IntPtr key);
    [DllImport("bcrypt.dll")]
    private static extern int BCryptCloseAlgorithmProvider(IntPtr algorithm, int flags);

    private static void Check(int status, string operation)
    {
        if (status != 0) throw new CryptographicException(operation + " failed (NTSTATUS " + status.ToString("X8") + ").");
    }

    private sealed class Gcm : IDisposable
    {
        private IntPtr algorithm;
        private IntPtr key;
        private byte[] keyObject;

        public Gcm(byte[] secret)
        {
            Check(BCryptOpenAlgorithmProvider(out algorithm, AesAlgorithm, null, 0), "BCryptOpenAlgorithmProvider");
            byte[] mode = Encoding.Unicode.GetBytes(GcmMode + "\0");
            Check(BCryptSetProperty(algorithm, "ChainingMode", mode, mode.Length, 0), "BCryptSetProperty");
            byte[] length = new byte[4];
            int returned;
            Check(BCryptGetProperty(algorithm, "ObjectLength", length, length.Length, out returned, 0), "BCryptGetProperty");
            int objectLength = BitConverter.ToInt32(length, 0);
            keyObject = new byte[objectLength];
            Check(BCryptGenerateSymmetricKey(algorithm, out key, keyObject, keyObject.Length, secret, secret.Length, 0), "BCryptGenerateSymmetricKey");
        }

        public byte[] Encrypt(byte[] nonce, byte[] aad, byte[] plain, out byte[] tag)
        {
            tag = new byte[TagBytes];
            return Transform(nonce, aad, plain, tag, true);
        }

        public byte[] Decrypt(byte[] nonce, byte[] aad, byte[] cipher, byte[] tag)
        {
            return Transform(nonce, aad, cipher, tag, false);
        }

        private byte[] Transform(byte[] nonce, byte[] aad, byte[] input, byte[] tag, bool encrypt)
        {
            byte[] output = new byte[input.Length];
            GCHandle nonceHandle = GCHandle.Alloc(nonce, GCHandleType.Pinned);
            GCHandle aadHandle = GCHandle.Alloc(aad, GCHandleType.Pinned);
            GCHandle tagHandle = GCHandle.Alloc(tag, GCHandleType.Pinned);
            GCHandle inputHandle = GCHandle.Alloc(input, GCHandleType.Pinned);
            GCHandle outputHandle = GCHandle.Alloc(output, GCHandleType.Pinned);
            try
            {
                AuthInfo info = new AuthInfo();
                info.cbSize = Marshal.SizeOf(typeof(AuthInfo));
                info.dwInfoVersion = 1;
                info.pbNonce = nonceHandle.AddrOfPinnedObject();
                info.cbNonce = nonce.Length;
                info.pbAuthData = aadHandle.AddrOfPinnedObject();
                info.cbAuthData = aad.Length;
                info.pbTag = tagHandle.AddrOfPinnedObject();
                info.cbTag = tag.Length;
                int produced;
                int status = encrypt
                    ? BCryptEncrypt(key, inputHandle.AddrOfPinnedObject(), input.Length, ref info, IntPtr.Zero, 0, outputHandle.AddrOfPinnedObject(), output.Length, out produced, 0)
                    : BCryptDecrypt(key, inputHandle.AddrOfPinnedObject(), input.Length, ref info, IntPtr.Zero, 0, outputHandle.AddrOfPinnedObject(), output.Length, out produced, 0);
                Check(status, encrypt ? "AES-GCM encrypt" : "AES-GCM authenticate/decrypt");
                if (produced != input.Length) throw new CryptographicException("Unexpected GCM output length.");
                return output;
            }
            finally
            {
                nonceHandle.Free(); aadHandle.Free(); tagHandle.Free(); inputHandle.Free(); outputHandle.Free();
            }
        }

        public void Dispose()
        {
            if (key != IntPtr.Zero) { BCryptDestroyKey(key); key = IntPtr.Zero; }
            if (algorithm != IntPtr.Zero) { BCryptCloseAlgorithmProvider(algorithm, 0); algorithm = IntPtr.Zero; }
            if (keyObject != null) Array.Clear(keyObject, 0, keyObject.Length);
        }
    }

    private static byte[] WrapKey(byte[] key, X509Certificate2 certificate)
    {
        using (RSA rsa = certificate.GetRSAPublicKey())
        {
            if (rsa == null) throw new CryptographicException("Recipient certificate must contain an RSA public key.");
            return rsa.Encrypt(key, RSAEncryptionPadding.OaepSHA256);
        }
    }

    private static byte[] UnwrapKey(byte[] wrapped, X509Certificate2 certificate)
    {
        using (RSA rsa = certificate.GetRSAPrivateKey())
        {
            if (rsa == null) throw new CryptographicException("Recovery certificate has no RSA private key.");
            return rsa.Decrypt(wrapped, RSAEncryptionPadding.OaepSHA256);
        }
    }

    private static void WriteUInt32(BinaryWriter writer, uint value) { writer.Write(value); }

    private static byte[] MakeNonce(byte[] prefix, ulong counter)
    {
        byte[] nonce = new byte[12];
        Buffer.BlockCopy(prefix, 0, nonce, 0, 4);
        for (int i = 0; i < 8; i++) nonce[4 + i] = (byte)(counter >> (56 - 8 * i));
        return nonce;
    }

    private static byte[] MakeAad(byte[] headerHash, ulong counter, int length)
    {
        byte[] aad = new byte[44];
        Buffer.BlockCopy(headerHash, 0, aad, 0, 32);
        for (int i = 0; i < 8; i++) aad[32 + i] = (byte)(counter >> (56 - 8 * i));
        aad[40] = (byte)length; aad[41] = (byte)(length >> 8); aad[42] = (byte)(length >> 16); aad[43] = (byte)(length >> 24);
        return aad;
    }

    private static byte[] ReadExact(BinaryReader reader, int count)
    {
        byte[] value = reader.ReadBytes(count);
        if (value.Length != count) throw new InvalidDataException("Truncated encrypted backup.");
        return value;
    }

    private static byte[] ReadHeader(BinaryReader reader, Stream stream, out byte[] prefix, out int chunkSize, out long dataOffset)
    {
        MemoryStream saved = new MemoryStream();
        byte[] magic = ReadExact(reader, Magic.Length); saved.Write(magic, 0, magic.Length);
        if (!Equal(magic, Magic)) throw new InvalidDataException("Unknown authenticated backup format.");
        uint wrappedLength = reader.ReadUInt32();
        byte[] lengthBytes = BitConverter.GetBytes(wrappedLength); saved.Write(lengthBytes, 0, lengthBytes.Length);
        if (wrappedLength < 64 || wrappedLength > 1024 * 1024) throw new InvalidDataException("Invalid wrapped-key header.");
        byte[] wrapped = ReadExact(reader, (int)wrappedLength); saved.Write(wrapped, 0, wrapped.Length);
        prefix = ReadExact(reader, 4); saved.Write(prefix, 0, prefix.Length);
        chunkSize = reader.ReadInt32(); byte[] chunkBytes = BitConverter.GetBytes(chunkSize); saved.Write(chunkBytes, 0, chunkBytes.Length);
        if (chunkSize < 1 || chunkSize > 16 * 1024 * 1024) throw new InvalidDataException("Invalid authenticated chunk size.");
        dataOffset = stream.Position;
        return saved.ToArray();
    }

    private static bool Equal(byte[] left, byte[] right)
    {
        if (left.Length != right.Length) return false;
        int different = 0;
        for (int i = 0; i < left.Length; i++) different |= left[i] ^ right[i];
        return different == 0;
    }

    public static void Validate(string input)
    {
        using (FileStream file = new FileStream(input, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (BinaryReader reader = new BinaryReader(file))
        {
            byte[] prefix; int chunkSize; long offset;
            byte[] header = ReadHeader(reader, file, out prefix, out chunkSize, out offset);
            if (file.Length <= offset) throw new InvalidDataException("Encrypted backup has no authenticated data records.");
            while (file.Position < file.Length)
            {
                int size = reader.ReadInt32();
                if (size < 1 || size > chunkSize) throw new InvalidDataException("Invalid encrypted record length.");
                long remaining = file.Length - file.Position;
                if (remaining < (long)size + TagBytes) throw new InvalidDataException("Truncated encrypted record.");
                file.Seek((long)size + TagBytes, SeekOrigin.Current);
            }
        }
    }

    public static void Protect(string input, string output, string certificatePath)
    {
        string cipherPath = output + "." + Guid.NewGuid().ToString("N") + ".cipher-work";
        bool cipherCreated = false;
        bool outputCreated = false;
        byte[] secret = new byte[32]; byte[] prefix = new byte[4];
        using (RandomNumberGenerator rng = RandomNumberGenerator.Create()) { rng.GetBytes(secret); rng.GetBytes(prefix); }
        try
        {
            using (X509Certificate2 cert = new X509Certificate2(certificatePath))
            {
                byte[] wrapped = WrapKey(secret, cert);
                using (MemoryStream headerStream = new MemoryStream())
                using (BinaryWriter headerWriter = new BinaryWriter(headerStream))
                {
                    headerWriter.Write(Magic); WriteUInt32(headerWriter, (uint)wrapped.Length); headerWriter.Write(wrapped); headerWriter.Write(prefix); headerWriter.Write(ChunkBytes); headerWriter.Flush();
                    byte[] header = headerStream.ToArray();
                    byte[] headerHash;
                    using (SHA256 sha = SHA256.Create()) headerHash = sha.ComputeHash(header);
                    using (Gcm gcm = new Gcm(secret))
                    using (FileStream source = new FileStream(input, FileMode.Open, FileAccess.Read, FileShare.Read))
                    using (FileStream cipher = new FileStream(cipherPath, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        cipherCreated = true;
                        using (BinaryWriter cipherWriter = new BinaryWriter(cipher))
                        {
                            byte[] plain = new byte[ChunkBytes]; ulong counter = 0;
                            int count;
                            while ((count = source.Read(plain, 0, plain.Length)) > 0)
                            {
                                byte[] part = new byte[count]; Buffer.BlockCopy(plain, 0, part, 0, count);
                                byte[] tag; byte[] encrypted = gcm.Encrypt(MakeNonce(prefix, counter), MakeAad(headerHash, counter, count), part, out tag);
                                cipherWriter.Write(count); cipherWriter.Write(encrypted); cipherWriter.Write(tag);
                                Array.Clear(part, 0, part.Length); Array.Clear(encrypted, 0, encrypted.Length); Array.Clear(tag, 0, tag.Length);
                                if (counter == UInt64.MaxValue) throw new CryptographicException("GCM nonce counter exhausted.");
                                counter++;
                            }
                            cipherWriter.Flush(); cipher.Flush(true); Array.Clear(plain, 0, plain.Length);
                        }
                    }
                    using (FileStream result = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        outputCreated = true;
                        using (BinaryWriter writer = new BinaryWriter(result))
                        using (SHA256 sha = SHA256.Create())
                        using (FileStream cipher = new FileStream(cipherPath, FileMode.Open, FileAccess.Read, FileShare.Read))
                        {
                            writer.Write(header);
                            byte[] buffer = new byte[64 * 1024]; int n;
                            while ((n = cipher.Read(buffer, 0, buffer.Length)) > 0) writer.Write(buffer, 0, n);
                            writer.Flush(); result.Flush(true);
                        }
                    }
                    Array.Clear(headerHash, 0, headerHash.Length);
                }
            }
        }
        catch
        {
            if (outputCreated && File.Exists(output)) File.Delete(output);
            throw;
        }
        finally
        {
            Array.Clear(secret, 0, secret.Length);
            if (cipherCreated && File.Exists(cipherPath)) File.Delete(cipherPath);
        }
    }

    public static void Unprotect(string input, string output, string certificatePath, string password)
    {
        bool outputCreated = false;
        byte[] prefix; int chunkSize; long dataOffset; byte[] header;
        try
        {
            using (FileStream source = new FileStream(input, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (BinaryReader reader = new BinaryReader(source))
            {
                header = ReadHeader(reader, source, out prefix, out chunkSize, out dataOffset);
                using (X509Certificate2 cert = new X509Certificate2(certificatePath, password, X509KeyStorageFlags.EphemeralKeySet))
                using (Gcm gcm = new Gcm(UnwrapKeyHeader(header, cert)))
                using (SHA256 sha = SHA256.Create())
                {
                    byte[] headerHash = sha.ComputeHash(header); ulong counter = 0;
                    using (FileStream result = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        outputCreated = true;
                        BinaryWriter writer = new BinaryWriter(result);
                        while (source.Position < source.Length)
                        {
                            int size = reader.ReadInt32();
                            if (size < 1 || size > chunkSize) throw new InvalidDataException("Invalid encrypted record length.");
                            byte[] encrypted = ReadExact(reader, size); byte[] tag = ReadExact(reader, TagBytes);
                            byte[] plain = gcm.Decrypt(MakeNonce(prefix, counter), MakeAad(headerHash, counter, size), encrypted, tag);
                            writer.Write(plain); Array.Clear(encrypted, 0, encrypted.Length); Array.Clear(tag, 0, tag.Length); Array.Clear(plain, 0, plain.Length);
                            if (counter == UInt64.MaxValue) throw new CryptographicException("GCM nonce counter exhausted.");
                            counter++;
                        }
                        writer.Flush(); result.Flush(true); writer.Dispose();
                    }
                    Array.Clear(headerHash, 0, headerHash.Length);
                }
            }
        }
        catch
        {
            if (outputCreated && File.Exists(output)) File.Delete(output);
            throw;
        }
    }

    private static byte[] UnwrapKeyHeader(byte[] header, X509Certificate2 cert)
    {
        using (MemoryStream stream = new MemoryStream(header))
        using (BinaryReader reader = new BinaryReader(stream))
        {
            ReadExact(reader, Magic.Length); uint length = reader.ReadUInt32();
            return UnwrapKey(ReadExact(reader, (int)length), cert);
        }
    }
}
'@

try {
    Add-Type -AssemblyName System.Security
    Add-Type -TypeDefinition $sourceCode -ReferencedAssemblies 'System.Security.dll'
    $inputFull = (Resolve-Path -LiteralPath $InputPath).Path
    if ($Mode -eq 'Validate') {
        [KmAuthenticatedBackup]::Validate($inputFull)
        Write-Output 'container_structure=valid; authentication=not_checked_without_recovery_key'
        exit 0
    }
    if ([string]::IsNullOrWhiteSpace($OutputPath) -or [string]::IsNullOrWhiteSpace($CertificatePath)) {
        throw 'Output and certificate paths are required.'
    }
    $outputFull = [IO.Path]::GetFullPath($OutputPath)
    $certificateFull = (Resolve-Path -LiteralPath $CertificatePath).Path
    if (Test-Path -LiteralPath $outputFull) { throw 'Destination already exists.' }
    if ($Mode -eq 'Protect') {
        [KmAuthenticatedBackup]::Protect($inputFull, $outputFull, $certificateFull)
    } else {
        $secure = Read-Host 'Senha do PFX de recuperação (entrada oculta)' -AsSecureString
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
        [KmAuthenticatedBackup]::Unprotect($inputFull, $outputFull, $certificateFull, $password)
        $password = $null
    }
    $createdOutput = $true
    $identity = (whoami).Trim()
    & icacls $outputFull '/inheritance:r' '/grant:r' "${identity}:(F)" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'ACL update failed.' }
    Write-Output "gcm_$($Mode.ToLowerInvariant())=ok"
    exit 0
} catch {
    if ($createdOutput -and (Test-Path -LiteralPath $outputFull)) {
        Remove-Item -LiteralPath $outputFull -Force -ErrorAction SilentlyContinue
    }
    [Console]::Error.WriteLine('Authenticated encryption operation failed; details withheld.')
    exit 1
}
