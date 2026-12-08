import {describe,it,expect} from "vitest";
import {convert} from "../utils/unitConversion";
import {parseFracLatex,toMixedFracLatex} from "../components/fractionDisplay";
import {splitSystemLatex} from "../components/systemSplit";

// Independent reference points (not derived from UNITS, nor from the
// production conversion formula). S19 survivors in 16133048012:
// unitConversion 1536–1560, fractionDisplay 1169–1200, systemSplit 1202+.
describe("S19 scalar conversion contracts",()=>{
  it.each([
    ["c","f",-40,-40],["c","f",100,212],["c","k",0,273.15],
    ["f","c",32,0],["f","c",98.6,37],["f","k",-459.67,0],
    ["k","c",0,-273.15],["k","f",273.15,32],["k","f",373.15,212],
    ["c","c",-15,-15],["f","f",73,73],["k","k",123.5,123.5],
  ] as const)("%s to %s at %s", (from,to,input,expected)=>{
    expect(convert("temperature",input,from,to)).toBeCloseTo(expected,9);
  });
  it("rejects unknown temperature and dimensional units with the original diagnostic",()=>{
    expect(()=>convert("temperature",2,"bad","c")).toThrow('Unidad de temperatura desconocida: "bad".');
    expect(()=>convert("temperature",2,"c","bad")).toThrow('Unidad de temperatura desconocida: "bad".');
    expect(()=>convert("length",2,"kg","m")).toThrow('Unidad desconocida en la categoría "length": "kg" o "m".');
    expect(()=>convert("length",2,"m","kg")).toThrow('Unidad desconocida en la categoría "length": "m" o "kg".');
  });
  it.each([
    ["length",1,"in","cm",2.54],["length",1,"mi","m",1609.344],
    ["mass",1,"lb","g",453.59237],["time",2,"day","h",48],
    ["area",1,"ha","m2",10000],["volume",1,"gal","l",3.785411784],
    ["speed",36,"kmh","mps",10],["storage",1,"kb","bit",8000],
    ["pressure",1,"atm","pa",101325],["energy",1,"kwh","j",3600000],
    ["power",1.5,"kw","w",1500],["force",1,"kgf","n",9.80665],
  ] as const)("%s: %s %s to %s",(category,input,from,to,expected)=>{
    expect(convert(category,input,from,to)).toBeCloseTo(expected,8);
    expect(convert(category,expected,to,from)).toBeCloseTo(input,8);
  });
});
describe("S19 exact fraction display contracts",()=>{
  it.each([
    [" \\frac{57}{2} ",57,2],["- \\frac{7}{3}",-7,3],["-\\frac{1}{9}",-1,9],["\\frac{0}{5}",0,5],
  ] as const)("parses %s exactly",(source,n,d)=>expect(parseFracLatex(source)).toEqual({n,d}));
  it.each(["\\frac{2}{0}","\\frac{a}{2}","\\frac{1.5}{2}","2+\\frac{1}{3}","\\frac{1}{3}+2","\\frac{1}{-2}","0.5","\\frac{}{3}","\\frac{3}{}"])("rejects noncanonical fraction %s",(source)=>expect(parseFracLatex(source)).toBeNull());
  it.each([[7,3,"2\\frac{1}{3}"],[-7,3,"-2\\frac{1}{3}"],[6,3,"2"],[-6,3,"-2"],[3,3,"1"],[2,3,null],[-2,3,null],[0,3,null]] as const)("mixed %s/%s",(n,d,expected)=>expect(toMixedFracLatex(n,d)).toBe(expected));
});
describe("S19 system row boundary contracts",()=>{
  it("trims each row and omits empty rows while preserving order and relations",()=>{
    expect(splitSystemLatex("\\begin{cases} x+y=1 \\\\  \\\\  x-y=3 \\\\ y<5 \\end{cases}")).toEqual(["x+y=1","x-y=3","y<5"]);
  });
  it.each(["x=1","\\begin{cases}x=1\\end{cases}","\\begin{cases}x=1\\\\  \\end{cases}","\\begin{cases}\\\\\\end{cases}","\\begin{cases}x=1\\\\y=2"])("rejects incomplete system %s",(s)=>expect(splitSystemLatex(s)).toBeNull());
});
