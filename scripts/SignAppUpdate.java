/* Run as Java source (JDK 17+). A dedicated domain separates this protocol
 * from APK signatures. The private key never leaves the keystore process. */
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.Signature;
import java.util.Base64;

class SignAppUpdate {
    static char[] password(String variable, String label) {
        String configured = System.getenv(variable);
        if (configured != null) return configured.toCharArray();
        if (System.console() == null) throw new IllegalStateException("Missing " + variable);
        return System.console().readPassword("%s: ", label);
    }

    public static void main(String[] args) throws Exception {
        char[] storePassword = password("LUMAFLASH_STORE_PASSWORD", "Keystore password");
        KeyStore keys = KeyStore.getInstance(new File(args[0]), storePassword);
        char[] password = System.getenv("LUMAFLASH_KEY_PASSWORD") == null
            ? storePassword : System.getenv("LUMAFLASH_KEY_PASSWORD").toCharArray();
        PrivateKey key = (PrivateKey) keys.getKey(args[1], password);
        if (key == null) throw new IllegalArgumentException("Unknown signer alias");
        byte[] data = args[2].getBytes(StandardCharsets.US_ASCII);
        Signature signer = Signature.getInstance("SHA256withRSA");
        signer.initSign(key);
        if (args.length != 4 && (args.length != 5 || !args[4].equals("library")))
            throw new IllegalArgumentException("Unknown release domain");
        String domain = args.length == 5 ? "LumaFlash firmware library v1\n" : "LumaFlash app update v1\n";
        signer.update(domain.getBytes(StandardCharsets.US_ASCII));
        signer.update(data);
        Base64.Encoder b64 = Base64.getEncoder();
        Files.writeString(Path.of(args[3]), String.format("{\"key\":\"%s\",\"signed\":\"%s\",\"signature\":\"%s\"}%n",
            b64.encodeToString(keys.getCertificate(args[1]).getPublicKey().getEncoded()),
            b64.encodeToString(data), b64.encodeToString(signer.sign())));
    }
}
