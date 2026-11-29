import com.knuddels.jtokkit.Encodings;
import com.knuddels.jtokkit.api.Encoding;
import com.knuddels.jtokkit.api.EncodingType;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

// r132 AR-4 - 표준입력의 "줄번호<TAB>base64(본문)" 마다 cl100k_base 토큰 수를 "줄번호<TAB>토큰수" 로 낸다 (Spring AI TokenTextSplitter 가 쓰는 계수기와 같은 jtokkit, 요청 없음)
public class TokenCount {
    public static void main(String[] args) throws Exception {
        Encoding enc = Encodings.newDefaultEncodingRegistry().getEncoding(EncodingType.CL100K_BASE);
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        String line;
        while ((line = in.readLine()) != null) {
            String[] p = line.split("\t", 2);
            String text = new String(Base64.getDecoder().decode(p[1]), StandardCharsets.UTF_8);
            System.out.println(p[0] + "\t" + enc.countTokens(text));
        }
    }
}
