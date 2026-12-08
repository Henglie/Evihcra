// bomb.cpp —— 反向压缩核心（C++，v12：对标 Evihcra 的标准 DEFLATE 膨胀编码）
//
// 原理（参照 github.com/Henglie/Evihcra）：
//   膨胀来自【极其低效但完全符合 RFC1951 的 DEFLATE 编码】，不塞任何无效数据：
//     - 每个 Huffman 块用"最宽动态表头"：286 个字面量/长度码长 + 30 个距离码长
//       全部用 7-bit 的 code-length code 写出，块结束符也是 15-bit ⇒ 单个表头约 2301 bit；
//     - 每个源字节用一个 15-bit 字面量码编码；
//     - 目标倍率(5x=500% / 100x=10000%)通过控制"每块装多少字节"实现，加 ±5% 抖动故不精确。
//   产物是【标准 ZIP】，method=8(DEFLATE)，unzip / WinRAR / 7z / Python / Java 均直接
//   解压出原文件（逐字节一致），根本不需要任何特定工具或"纸条"。
//
// "巧克力比喻"在这里对应的是编码本身：拍碎=拆成 Huffman 符号、纸条=块头的 Huffman 表、
// 靠纸条拼回=标准 inflate 解码。app 的"还原"按钮只是标准解压的便利入口，非必需。

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <ctime>
#include <vector>
#include <array>
#include <cmath>
#include <algorithm>
#include <string>
#include "zlib.h"

#ifdef ANDROID
#include <jni.h>
#endif

struct BombResult { uint64_t original; uint64_t archive; double ratio; int ok; };

static uint32_t rnd(uint64_t& s){
    s ^= s>>12; s ^= s<<25; s ^= s>>27;
    return (uint32_t)((s * 2685821657736338717ULL) >> 32);
}
static void put16(uint8_t* p, uint16_t v){ p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); }
static void put32(uint8_t* p, uint32_t v){ p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); p[2]=(uint8_t)(v>>16); p[3]=(uint8_t)(v>>24); }
static uint16_t get16(const uint8_t* p){ return (uint16_t)(p[0]|((uint16_t)p[1]<<8)); }
static uint32_t get32(const uint8_t* p){ return (uint32_t)p[0]|((uint32_t)p[1]<<8)|((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24); }

static void baseName(const char* path, char* out, size_t cap){
    const char* p=path;
    const char* s=strrchr(p,'/'); if(s) p=s+1;
    const char* t=strrchr(p,'\\'); if(t) p=t+1;
    snprintf(out,cap,"%s",p);
    if(out[0]==0) snprintf(out,cap,"src.bin");
}

// ---------- RFC1951 Huffman 码生成（canonical + 位反转，DEFLATE 为 MSB-first 传送）----------
struct Code { unsigned value=0, size=0; };
static std::vector<Code> codes(const std::vector<unsigned>& lengths){
    unsigned counts[16]={}, next[16]={};
    for(auto n:lengths) if(n) ++counts[n];
    unsigned code=0;
    for(unsigned n=1;n<=15;++n){ code=(code+counts[n-1])<<1; next[n]=code; }
    std::vector<Code> res;
    for(auto n:lengths){
        unsigned v=n?next[n]++:0, rev=0;
        for(unsigned j=0;j<n;++j){ rev=(rev<<1)|(v&1); v>>=1; }
        res.push_back({rev,n});
    }
    return res;
}

// ---------- LSB-first 位写入器 ----------
struct BitWriter {
    std::vector<uint8_t> out; uint64_t buf=0; unsigned cnt=0;
    void put(uint32_t v,unsigned bits){ buf|=(uint64_t)v<<cnt; cnt+=bits; while(cnt>=8){ out.push_back((uint8_t)buf); buf>>=8; cnt-=8; } }
    void put(const Code& c){ put(c.value,c.size); }
    void bitstring(const std::vector<uint8_t>& b,unsigned bits){
        unsigned at=0;
        while(bits>=32){ uint32_t v=(uint32_t)b[at]|((uint32_t)b[at+1]<<8)|((uint32_t)b[at+2]<<16)|((uint32_t)b[at+3]<<24); put(v,32); at+=4; bits-=32; }
        while(bits>=8){ put(b[at++],8); bits-=8; }
        if(bits) put(b[at]&((1u<<bits)-1),bits);
    }
    void finish(){ if(cnt){ out.push_back((uint8_t)buf); cnt=0; buf=0; } }
};

// ---------- 最宽动态 Huffman 表（fat book）----------
struct Book {
    std::vector<unsigned> lengths, distances{1}, cl;
    std::vector<Code> literals, meta;
    unsigned overhead=0, header_bits=0;
    std::vector<uint8_t> header;
    Book(): lengths(256,15), cl(19,5){
        // 286 个字面量/长度码长：256 个字面量 15-bit，块结束符 15-bit，其余补齐使 Kraft 完整
        lengths.push_back(15);
        const unsigned room=32768-257;
        for(unsigned n=1;n<=15;++n) if(room&(1u<<(15-n))) lengths.push_back(n);
        lengths.resize(286,0);
        distances.assign(30,5); distances[0]=distances[1]=4;
        for(unsigned i=0;i<16;++i) cl[i]=7; cl[16]=1; cl[17]=2; cl[18]=3;
        literals=codes(lengths); meta=codes(cl);
        overhead=3+5+5+4+19*3+lengths[256];
        for(auto n:lengths) overhead+=meta[n].size;
        for(auto n:distances) overhead+=meta[n].size;
        BitWriter w;
        w.put(2,2);                              // BTYPE=10 动态 Huffman
        w.put((unsigned)(lengths.size()-257),5); // HLIT
        w.put((unsigned)(distances.size()-1),5); // HDIST
        w.put(15,4);                             // HCLEN=19
        const unsigned order[]={16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15};
        for(auto s:order) w.put(cl[s],3);
        for(auto l:lengths) w.put(meta[l]);
        for(auto l:distances) w.put(meta[l]);
        w.finish();
        header_bits=overhead-1-lengths[256];     // 去掉单独写的 BFINAL 与块结束符
        header=w.out;
    }
};
static const Book& fat(){ static const Book b; return b; }

// ---------- 生成标准 ZIP（单个 DEFLATE 条目，膨胀编码）----------
static BombResult generate(const char* srcPath, const char* outPath, uint32_t times){
    BombResult res{0,0,0,1};
    if(times<2) times=5; if(times>60000) times=60000;
    FILE* f=fopen(srcPath,"rb"); if(!f) return res;
    if(fseek(f,0,SEEK_END)!=0){fclose(f);return res;}
    long sz=ftell(f); if(sz<=0||sz>0x70000000L){fclose(f);return res;}
    uint64_t D=(uint64_t)sz; fseek(f,0,SEEK_SET);
    std::vector<uint8_t> src((size_t)D);
    if(fread(src.data(),1,(size_t)D,f)!=D){fclose(f);return res;}
    fclose(f);

    uint64_t gseed=(uint64_t)time(nullptr)*1000003ULL ^ (uint64_t)clock() ^ (uint64_t)(uintptr_t)src.data();

    char ename[256]; baseName(srcPath,ename,sizeof(ename));
    uint16_t L=(uint16_t)strlen(ename);
    uint64_t zipOH=98+2*(uint64_t)L; // 本地头30 + 中央目录46 + EOCD22 + 2×文件名

    // 目标体积带 ±5% 抖动 ⇒ 倍率"大致满足但不精确"
    double jitter=0.95+((rnd(gseed)%1000)/1000.0)*0.10;
    uint64_t target=(uint64_t)((double)D*(double)times*jitter);
    if(target<=zipOH+64) target=zipOH+64;

    const Book& bk=fat();
    // 由 target 反解块数：target_bits ≈ blocks*overhead + D*15
    long double bits=(long double)target*8.0L-(long double)D*15.0L;
    uint64_t k=(uint64_t)std::round(bits/(long double)bk.overhead);
    if(k<1) k=1; if(k>D) k=D;

    // 写膨胀的 DEFLATE 流
    BitWriter w;
    uint64_t q=D/k, r=D%k, pos=0;
    for(uint64_t blk=0;blk<k;++blk){
        w.put(blk+1==k?1u:0u,1);          // BFINAL
        w.bitstring(bk.header,bk.header_bits);
        uint64_t left=q+(blk<r?1:0);
        for(uint64_t i=0;i<left;++i) w.put(bk.literals[src[pos++]]);
        w.put(bk.literals[256]);           // 块结束符
    }
    w.finish();

    uint32_t crc=(uint32_t)crc32(0L,src.data(),(uInt)D);
    FILE* out=fopen(outPath,"wb"); if(!out) return res;

    // 本地头（30 字节）
    uint8_t lh[30]; memset(lh,0,sizeof(lh));
    put32(lh+0,0x04034b50); put16(lh+4,20); put16(lh+6,0);
    put16(lh+8,8);                          // method=8 DEFLATE
    put32(lh+14,crc); put32(lh+18,(uint32_t)w.out.size()); put32(lh+22,(uint32_t)D);
    put16(lh+26,L); put16(lh+28,0);
    fwrite(lh,1,30,out); fwrite(ename,1,L,out); fwrite(w.out.data(),1,w.out.size(),out);

    // 中央目录（46 字节 + 文件名）—— method 在 cd+10
    uint32_t cdOff=(uint32_t)(30+L+w.out.size());
    uint8_t cd[46]; memset(cd,0,sizeof(cd));
    put32(cd+0,0x02014b50); put16(cd+4,20); put16(cd+6,20);
    put16(cd+8,0); put16(cd+10,8);          // flags=0, method=8
    put32(cd+16,crc); put32(cd+20,(uint32_t)w.out.size()); put32(cd+24,(uint32_t)D);
    put16(cd+28,L); put16(cd+30,0); put16(cd+32,0);
    put16(cd+34,0); put16(cd+36,0); put32(cd+38,0);
    put32(cd+42,0);                         // 本地头偏移=0
    fwrite(cd,1,46,out); fwrite(ename,1,L,out);
    uint32_t cdSize=46+L;

    // EOCD（22 字节）
    uint8_t eo[22]; memset(eo,0,sizeof(eo));
    put32(eo+0,0x06054b50); put16(eo+8,1); put16(eo+10,1);
    put32(eo+12,cdSize); put32(eo+16,cdOff);
    fwrite(eo,1,22,out);

    uint64_t total=(uint64_t)ftell(out); fclose(out);
    res.original=D; res.archive=total; res.ratio=(double)total/(double)D; res.ok=0;
    return res;
}

// ---------- 标准解压（raw inflate）：任何解压软件都能做，app 按钮只是便利入口 ----------
static int restore(const char* pkgPath, const char* outPath){
    FILE* f=fopen(pkgPath,"rb"); if(!f) return -1;
    if(fseek(f,0,SEEK_END)!=0){fclose(f);return -2;}
    long fsz=ftell(f); long e=-1;
    for(long p=fsz-22;p>=0 && p>fsz-66000;p--){
        if(fseek(f,p,SEEK_SET)!=0) break;
        uint8_t s[4]; if(fread(s,1,4,f)==4 && get32(s)==0x06054b50){e=p;break;}
    }
    if(e<0){fclose(f);return -3;}
    if(fseek(f,e+16,SEEK_SET)!=0){fclose(f);return -4;}
    uint8_t b[4]; if(fread(b,1,4,f)!=4){fclose(f);return -5;}
    uint32_t cdOff=get32(b);
    if(fseek(f,cdOff,SEEK_SET)!=0){fclose(f);return -6;}
    uint8_t cd[46]; if(fread(cd,1,46,f)!=46){fclose(f);return -7;}
    if(get32(cd)!=0x02014b50){fclose(f);return -8;}
    uint16_t method=get16(cd+10);
    uint32_t csize=get32(cd+20), usize=get32(cd+24), lhOff=get32(cd+42);
    uint16_t nl=get16(cd+28), el=get16(cd+30), cl=get16(cd+32);
    (void)nl;(void)el;(void)cl;
    if(method!=8){fclose(f);return -9;}
    if(fseek(f,lhOff,SEEK_SET)!=0){fclose(f);return -10;}
    uint8_t lh[30]; if(fread(lh,1,30,f)!=30){fclose(f);return -11;}
    if(get32(lh)!=0x04034b50){fclose(f);return -12;}
    uint16_t lnl=get16(lh+26), lel=get16(lh+28);
    if(fseek(f,lnl+lel,SEEK_CUR)!=0){fclose(f);return -13;}
    std::vector<uint8_t> comp(csize), plain(usize);
    if(fread(comp.data(),1,csize,f)!=csize){fclose(f);return -14;}
    z_stream zs; memset(&zs,0,sizeof(zs));
    if(inflateInit2(&zs,-15)!=Z_OK){fclose(f);return -15;}
    zs.next_in=comp.data(); zs.avail_in=(uInt)csize;
    zs.next_out=plain.data(); zs.avail_out=(uInt)usize;
    int zr=inflate(&zs,Z_FINISH);
    inflateEnd(&zs);
    if(zr!=Z_STREAM_END || zs.total_out!=usize){fclose(f);return -16;}
    FILE* out=fopen(outPath,"wb"); if(!out){fclose(f);return -17;}
    fwrite(plain.data(),1,usize,out); fclose(out); fclose(f);
    return 0;
}

#ifdef ANDROID
extern "C" JNIEXPORT jstring JNICALL
Java_com_bombapp_MainActivity_generateBomb(JNIEnv* env, jobject thiz, jstring jsrc, jstring jout, jint times){
    const char* src=env->GetStringUTFChars(jsrc,nullptr);
    const char* out=env->GetStringUTFChars(jout,nullptr);
    BombResult r=generate(src,out,(uint32_t)times);
    env->ReleaseStringUTFChars(jsrc,src); env->ReleaseStringUTFChars(jout,out);
    char buf[160]; snprintf(buf,sizeof(buf),"%.3f,%llu,%llu,%d",r.ratio,(unsigned long long)r.archive,(unsigned long long)r.original,r.ok);
    return env->NewStringUTF(buf);
}
extern "C" JNIEXPORT jstring JNICALL
Java_com_bombapp_MainActivity_restoreBomb(JNIEnv* env, jobject thiz, jstring jpkg, jstring jout){
    const char* pkg=env->GetStringUTFChars(jpkg,nullptr);
    const char* out=env->GetStringUTFChars(jout,nullptr);
    int r=restore(pkg,out);
    env->ReleaseStringUTFChars(jpkg,pkg); env->ReleaseStringUTFChars(jout,out);
    char buf[64]; snprintf(buf,sizeof(buf),"%d",r);
    return env->NewStringUTF(buf);
}
#else
int main(int argc,char** argv){
    if(argc>=4 && strcmp(argv[1],"-r")==0){
        int r=restore(argv[2],argv[3]);
        printf("还原: %s (标准解压，任何工具都能做)\n", r==0?"OK":"失败");
        return r;
    }
    if(argc<4){ printf("用法: %s <源文件> <输出包> [倍率:5=500%%,100=10000%%]\n",argv[0]); return 1; }
    uint32_t times=(uint32_t)strtoul(argv[3],nullptr,10);
    BombResult r=generate(argv[1],argv[2],times);
    printf("原始=%llu 包大小=%llu 倍率=%.4f (%.1f%%) ok=%d\n",
           (unsigned long long)r.original,(unsigned long long)r.archive,r.ratio,r.ratio*100,r.ok);
    return r.ok;
}
#endif
