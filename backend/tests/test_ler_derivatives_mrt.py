"""Frozen LER source rows and independent analytic HTTP derivative oracles."""
import gzip
import hashlib
from pathlib import Path
import pytest
import sympy as sp
from fastapi.testclient import TestClient
from app.main import app
raw=gzip.decompress((Path(__file__).resolve().parents[2]/"qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz").read_bytes())
assert hashlib.sha256(raw).hexdigest()=="bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912"
rows=[
    ("DV-M-01","\\frac{d}{dx}\\left(x^{2}\\ln x\\right)","37898e94a5f998a0edf822a04c018b63ff8e6cc6a3e938b631c0d6cd137d48b8","x^2*ln(x)","2*x*ln(x)+x",1,[0.2,1,4]),
    ("DV-M-02","\\frac{d}{dx}\\sqrt{\\ln x}","2ca6d6f3650686fdc8ee2b9d0f4f0ced340ba50462ee1d0cc5742fdba20ad6a7","sqrt(ln(x))","1/(2*x*sqrt(ln(x)))",1,[1.2,2,5]),
    ("DV-M-03","\\frac{d}{dx}\\ln\\sqrt{x^{2}+1}","2b722b70dbc097c0d480151a6a1b268b0b6012a6f994dfdee34c0452c0bc4afa","ln(sqrt(x^2+1))","x/(x^2+1)",1,[-2,0,3]),
    ("DV-M-04","\\frac{d}{dx}e^{\\sqrt{x}}","bce63bf3e9d8f1e2823ab27c3ea071bb735dcf6e636aa1afc06b25a0aafca02b","exp(sqrt(x))","exp(sqrt(x))/(2*sqrt(x))",1,[0.2,1,4]),
    ("DV-M-05","\\frac{d}{dx}\\sqrt{e^{x}+1}","db7802818d2d537ac419f4ac88f68e690e0708444c1365f36da1c33d8c28b309","sqrt(exp(x)+1)","exp(x)/(2*sqrt(exp(x)+1))",1,[-2,0,2]),
    ("DV-M-06","\\frac{d}{dx}\\left(\\sqrt{x}\\,\\ln x\\right)","aae6b66cfbca2613bb0435c522cfc4796ebd45c96a7dff4a6ba7fefd58e5a45e","sqrt(x)*ln(x)","(ln(x)+2)/(2*sqrt(x))",1,[0.2,1,4]),
    ("DV-M-07","\\frac{d}{dx}x^{x}","cf6efe5c381ae5863de50e2e24eb39eca66237f1468a41f540faf546fd96e5c4","x^x","x^x*(ln(x)+1)",1,[0.2,1,3]),
    ("DV-M-09","\\frac{d}{dx}x^{x^{x}}","ce11a415871b61ba9d8c31a7e66c3291d22bd6ddf314688f19cfbaa02f553c20","x^(x^x)","x^(x^x)*(x^x*(ln(x)+1)*ln(x)+x^(x-1))",1,[0.3,1,2]),
    ("DV-M-10","\\frac{d}{dx}\\frac{x^{3}\\sqrt{x+1}}{(x-2)^{2}}","6866667defe0b3b76ebad91c41eb8ccddf2f268ed3aa48d0995147a784303fda","x^3*sqrt(x+1)/(x-2)^2","x^3*sqrt(x+1)/(x-2)^2*(3/x+1/(2*(x+1))-2/(x-2))",1,[-0.5,0.5,3]),
    ("DV-R-01","\\frac{d}{dx}\\sqrt{x}","73d36f41ba89d7d808da8a73c00ca33ac4505d2a71c6d86cadc48a2a337380b2","sqrt(x)","1/(2*sqrt(x))",1,[0.2,1,4]),
    ("DV-R-03","\\frac{d}{dx}\\sqrt{x^{2}+1}","6c8593fd231c876b122e920651c2e51356f0271d55c1672e99f7248cbd1d63c1","sqrt(x^2+1)","x/sqrt(x^2+1)",1,[-2,0,3]),
    ("DV-R-04","\\frac{d}{dx}\\sqrt{1-x^{2}}","5f1a9f3a78ac51bd12a49c7d535c707f18851b208432cb30713ebf0809c1469c","sqrt(1-x^2)","-x/sqrt(1-x^2)",1,[-0.7,0,0.5]),
    ("DV-R-05","\\frac{d}{dx}\\left(x\\sqrt{x}\\right)","fa51d63d7f438abdea39650ca06338ea7cbea86595164c8121bc186085727020","x*sqrt(x)","3*sqrt(x)/2",1,[0.2,1,4]),
    ("DV-R-07","\\frac{d}{dx}\\sqrt{x+\\sqrt{x}}","ca65864edee20746cd1e9300aa7b2d821f2439c9e8ec86de6c6ffebeff6d5c63","sqrt(x+sqrt(x))","(2*sqrt(x)+1)/(4*sqrt(x)*sqrt(x+sqrt(x)))",1,[0.2,1,4]),
    ("DV-R-08","\\frac{d}{dx}\\sqrt{\\frac{1-x}{1+x}}","0458486ea812f55b0b0f8ea1ebd10be6fd81b0cccf51ecd93a2c8ef0abbd38dc","sqrt((1-x)/(1+x))","-1/((1+x)*sqrt(1-x^2))",1,[-0.7,0,0.5]),
    ("DV-T-01","\\frac{d}{dx}\\ln(\\sin x)","51a1d6a9ddc13ca4beae045d87e7c579f7ef72321d4ccb42fe4364c9cec675d2","ln(sin(x))","cot(x)",1,[0.3,1,2.5]),
    ("DV-T-02","\\frac{d}{dx}\\ln\\left(\\tan\\frac{x}{2}\\right)","cd6923dddfecb4b7c7eaf8c2e2f8a08337fdd1ba267b04c3193eb36cbc958e5c","ln(tan(x/2))","csc(x)",1,[0.3,1,2.5]),
    ("DV-T-03","\\frac{d}{dx}\\ln\\left(\\sec x+\\tan x\\right)","48ef9df194635b9c2c2167544530cdbff2e51541c1dc0c58fc82ce9447d17bbb","ln(sec(x)+tan(x))","sec(x)",1,[-0.8,0,0.8]),
    ("DV-T-04","\\frac{d}{dx}\\left(e^{x}\\cos x\\right)","18864437d8dfa56c2591bff8159c4a3b85b088ac5927da58c0e4224cbe7ab80c","exp(x)*cos(x)","exp(x)*(cos(x)-sin(x))",1,[-1,0,2]),
    ("DV-T-05","\\frac{d}{dx}\\left(x^{2}e^{x}\\cos x\\right)","20b0d9c2230bc7b1e0f951b5ec88a7b2c9828151423b2194c2d290f4a57e9935","x^2*exp(x)*cos(x)","exp(x)*((x^2+2*x)*cos(x)-x^2*sin(x))",1,[-1,0.5,2]),
    ("DV-T-06","\\frac{d}{dx}e^{\\sin x}","6c92ae9ec3b00d762c207b284bba331fd44cf901bbaecd07d5049294cb3e0c6a","exp(sin(x))","cos(x)*exp(sin(x))",1,[-1,0,2]),
    ("DV-T-07","\\frac{d}{dx}\\sqrt{1+\\sin^{2}x}","19b97107855f16b4e704e1836d63699c45edd7129d31b1d7a1038557fc7405fe","sqrt(1+sin(x)^2)","sin(x)*cos(x)/sqrt(1+sin(x)^2)",1,[-1,0.5,2]),
    ("DV-T-08","\\frac{d}{dx}\\arctan\\left(e^{x}\\right)","e5f93ed911ca01291f2f3e5cb94ecba2156b507cd693ed79f42ed3ce1a952977","atan(exp(x))","exp(x)/(1+exp(2*x))",1,[-1,0,2]),
    ("DV-T-09","\\frac{d}{dx}\\ln(\\arctan x)","46828fbcbe97795496303fb71306c14db473ea74a7e0d1afa4188775ae9a2263","ln(atan(x))","1/((1+x^2)*atan(x))",1,[0.2,1,4]),
    ("DV-T-10","\\frac{d}{dx}x^{\\sin x}","dd840f3c8f2f44e8e6489da4ffb930ad51050baecbdd5196aa30426d897c0c48","x^sin(x)","x^sin(x)*(cos(x)*ln(x)+sin(x)/x)",1,[0.2,1,3]),
    ("DV-T-11","\\frac{d}{dx}(\\sin x)^{x}","ca394500a32242ec6d79fb8504851ef1895e40023e6a2c355a11e4efb054d2ae","sin(x)^x","sin(x)^x*(ln(sin(x))+x*cot(x))",1,[0.3,1,2.5]),
    ("DV-T-12","\\frac{d^{2}}{dx^{2}}\\left(e^{x}\\sin x\\right)","3b43245475c23ff0af901998e36a6a2320484a7cea46540ff816ebc5001ddb2c","exp(x)*sin(x)","2*exp(x)*cos(x)",2,[-1,0,2]),
    ("DV-T-14","\\frac{d}{dx}\\ln\\left(\\cosh x\\right)","7c54a735e61e79adfe6550e12e0f44fba4d89fba590163340726e00d90bf327f","ln(cosh(x))","tanh(x)",1,[-2,0,2]),
    ("DV-T-15","\\frac{d}{dx}\\operatorname{arsinh}\\left(\\sqrt{x}\\right)","4e9554da112ce660f20e5931a24ffdbd3844e91ed972077674966037943b9f31","asinh(sqrt(x))","1/(2*sqrt(x*(1+x)))",1,[0.2,1,4]),
]
@pytest.mark.parametrize("case,literal,row_sha,expression,oracle,order,points",rows,ids=[r[0] for r in rows])
def test_literal_derivative(case,literal,row_sha,expression,oracle,order,points):
    row=next(r for r in raw.decode("utf-8-sig").splitlines() if f"| {case} |" in r)
    assert row.split("\x60")[1]==literal
    assert hashlib.sha256(row.encode()).hexdigest()==row_sha
    with TestClient(app) as client:
        response=client.post("/api/v1/derivative",json={"expression":expression,"variable":"x","order":order})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    x=sp.Symbol("x",real=True)
    local={"x":x,"ln":sp.log,"abs":sp.Abs}
    actual=sp.sympify(body["result_text"],locals=local)
    expected=sp.sympify(oracle,locals=local)
    assert not actual.has(sp.Derivative),body
    # Analytic formula is specified independently; numeric comparisons
    # do not prove global symbolic identity or completeness of the domain.
    for point in points:
        want=float(expected.subs(x,point))
        got=float(actual.subs(x,point))
        assert got==pytest.approx(want,rel=1e-8,abs=1e-8),body
    assert body["result_latex"]
