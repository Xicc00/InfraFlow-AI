// The identity provider's side of tests/saml_test.py: signs a SAML Response or Assertion with the JDK's own XML
// signature implementation (javax.xml.crypto, from Apache Santuario) — independent of the lxml code the server checks
// signatures with, so the test is not one implementation agreeing with itself.
//
//   java SamlSign.java <in.xml> <out.xml> <key.pk8.der> <cert.pem> <Response|Assertion> <signature method URI> <digest URI>
import javax.xml.crypto.dsig.*;
import javax.xml.crypto.dsig.dom.DOMSignContext;
import javax.xml.crypto.dsig.keyinfo.*;
import javax.xml.crypto.dsig.spec.*;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.transform.OutputKeys;
import javax.xml.transform.TransformerFactory;
import javax.xml.transform.dom.DOMSource;
import javax.xml.transform.stream.StreamResult;
import org.w3c.dom.*;
import java.nio.file.*;
import java.security.*;
import java.security.cert.*;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.List;

public class SamlSign {
    public static void main(String[] a) throws Exception {
        DocumentBuilderFactory f = DocumentBuilderFactory.newInstance();
        f.setNamespaceAware(true);
        Document d = f.newDocumentBuilder().parse(new java.io.File(a[0]));
        Element el = null;
        NodeList all = d.getElementsByTagNameNS("*", "*");
        for (int i = 0; i < all.getLength(); i++) {
            Element e = (Element) all.item(i);
            if (e.hasAttribute("ID")) e.setIdAttributeNS(null, "ID", true);
            if (el == null && a[4].equals(e.getLocalName()) && e.getNamespaceURI().startsWith("urn:oasis:names:tc:SAML:2.0")) el = e;
        }
        PrivateKey key = KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(Files.readAllBytes(Paths.get(a[2]))));
        X509Certificate cert = (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(Files.newInputStream(Paths.get(a[3])));
        XMLSignatureFactory fac = XMLSignatureFactory.getInstance("DOM");
        List<Transform> tr = List.of(fac.newTransform(Transform.ENVELOPED, (TransformParameterSpec) null),
                                     fac.newTransform(CanonicalizationMethod.EXCLUSIVE, (TransformParameterSpec) null));
        Reference ref = fac.newReference("#" + el.getAttribute("ID"), fac.newDigestMethod(a[6], null), tr, null, null);
        SignedInfo si = fac.newSignedInfo(fac.newCanonicalizationMethod(CanonicalizationMethod.EXCLUSIVE, (C14NMethodParameterSpec) null),
                                          fac.newSignatureMethod(a[5], null), List.of(ref));
        KeyInfoFactory kif = fac.getKeyInfoFactory();
        KeyInfo ki = kif.newKeyInfo(List.of(kif.newX509Data(List.of(cert))));
        Node after = null;                                   // the signature goes right after the Issuer (SAML core §5.4.1)
        for (Node n = el.getFirstChild(); n != null; n = n.getNextSibling())
            if (n instanceof Element && "Issuer".equals(n.getLocalName())) { after = n; break; }
        DOMSignContext ctx = new DOMSignContext(key, el, after == null ? el.getFirstChild() : after.getNextSibling());
        ctx.setDefaultNamespacePrefix("ds");
        fac.newXMLSignature(si, ki).sign(ctx);
        javax.xml.transform.Transformer t = TransformerFactory.newInstance().newTransformer();
        t.setOutputProperty(OutputKeys.OMIT_XML_DECLARATION, "yes");
        t.transform(new DOMSource(d), new StreamResult(new java.io.File(a[1])));
    }
}
