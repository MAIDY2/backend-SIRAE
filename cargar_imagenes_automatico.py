import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()

import cloudinary
import cloudinary.uploader
from apps_sirae.ingredientes.models import Ingrediente

# Si está en True, reemplaza las imágenes de Cloudinary que estaban erróneas
FORZAR_ACTUALIZAR = True
IMAGENES_MAPA = {
    1:  ("Leche",          "Imagen3-removebg-preview.png"),
    43: ("Yogurt",         "https://d1tiendas.vtexassets.com/arquivos/ids/201078-800-800?v=639179674502970000&width=800&height=800&aspect=true"),
    40: ("Lentejas",       "https://thumbs.dreamstime.com/b/lentejas-blancas-urad-dal-en-cer%C3%A1mica-sobre-fondo-blanco-257880661.jpg"),
    38: ("Arequipe",       "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQVaDgx0tuGsmSGxTsZF1glOfHHA688gQjQej7y8sE0kw&s=10"),
    39: ("Chocolate",      "https://ricafruit.com/wp-content/uploads/2023/03/chocolate_trad_grande-edited.jpeg"),
    2:  ("Carne de res",   "https://thumbs.dreamstime.com/z/pedazo-de-la-carne-de-vaca-en-plato-11245539.jpg"),
    44: ("Carne de cerdo", "https://apps.puebloweb.com/products-images/md/692375-49551.jpg?q=20260629112107"),
    45: ("Pollo",          "https://static3.depositphotos.com/1001416/194/i/950/depositphotos_1948073-stock-photo-the-crude-cut-chicken-on.jpg"),
    8:  ("Huevos",         "https://gourmet.expob2b.es/uploads/fotos_noticias/2018/02/17206-137822-como-determinamos-la-frescura-y-calidad-de-los-huevos.jpg"),
    27: ("Harina de trigo","https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQ0zzDvNky3fUWkyLaJf04ZKIyfX1NYCvN8Shelnhgzlg&s=10"),
    34: ("Harina de maíz", "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRl66jxEhw2TglGci4OjUbjKZt1BDEBesgRgeYqJDIhR3IFdCoSnQyDfg0&s=10"),
    30: ("Azúcar",         "https://png.pngtree.com/png-vector/20250207/ourmid/pngtree-granulated-refined-sugar-in-bowl-png-image_15419794.png"),
    26: ("Panela",         "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTX6ByOSzfLeCAfVyB3UhuHo2uuXGkWOhEFS-pu23K2YlLtTU6h3VZi5XIk&s=10"),
    25: ("Aceite vegetal", "Imagen2-removebg-preview.png"),
    29: ("Cabello de ángel", "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQFAK3VU8sP4S0v6QJ6QsqbDhQjWuzHJADulk-rAXmVE6vXvczNMd7JEwk&s=10"),
    33: ("Mantequilla",    "https://kitchenacademy.es/wp-content/uploads/Mantequilla-1030x582.jpg"),
    32: ("Sal",            "imagen_de_sal.pnj-removebg-preview.png"),
    35: ("Polvo de hornear","https://exitocol.vtexassets.com/arquivos/ids/37467759/Polvo-Para-Hornear-167233_a.jpg?v=639311256824370000"),
    20: ("Galleta",        "https://images.aws.nestle.recipes/resized/546910e19c08ec91b3345de4f718e09a_Original_NTH_Chocolate_Chip_Cookie_1080_850.jpg"),
    82: ("Galleta tipo crackers","https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRQP4RC2YG7rIUDYpPWr0TqX_ztlD8rzvIlM2pNR_FUq8hNeCD5ixNoqU5t&s=10"),
    36: ("Mayonesa",       "https://thumbs.dreamstime.com/b/mayonesa-en-el-peque%C3%B1o-cuenco-aislado-en-el-fondo-blanco-72840368.jpg"),
    41: ("Vinagre",        "https://tse4.mm.bing.net/th/id/OIP.nTxTHTQPmtyaBFrIM-5K5wHaHa?r=0&rs=1&pid=ImgDetMain&o=7&rm=3"),
    42: ("Orégano",        "https://fruverianda.com/wp-content/uploads/2020/05/Oregano.jpg"),
    57: ("Cilantro",       "https://img.magnific.com/fotos-premium/plato-cilantro-fresco-plato-blanco_960396-885920.jpg?semt=ais_hybrid&w=740&q=80"),
    64: ("Guascas crudas", "https://tse3.mm.bing.net/th/id/OIP.2f74twCFA-bYMuHYHQqroAHaEK?r=0&w=1280&h=720&rs=1&pid=ImgDetMain&o=7&rm=3"),
    50: ("Ajo",            "https://e01-elmundo.uecdn.es/assets/multimedia/imagenes/2022/05/06/16518296714044.jpg"),
    31: ("Avena",          "https://thumbs.dreamstime.com/b/grano-de-cereal-la-avena-vista-superior-granos-en-un-cuenco-fondo-blanco-103819910.jpg"),
    46: ("Papa criolla",   "https://images.unsplash.com/photo-1590165482129-1b8b27698780?w=600&q=80"),
    47: ("Papa acompañante","https://images.unsplash.com/photo-1518977676601-b53f82aba655?w=600&q=80"),
    59: ("Plátano hartón", "https://elhijodelafrutamadre.com/596-square_large_default/platano-verde-harton.jpg"),
    4:  ("Tomate",         "https://th.bing.com/th/id/R.f57a5866e438bb45a7350aeb39d2b671?rik=b3vOMfsPn%2fXUeg&riu=http%3a%2f%2ftododefrutasyverduras.weebly.com%2fuploads%2f5%2f5%2f6%2f9%2f55692091%2f4453933_orig.jpg&ehk=6mcwQ%2b0WtbT0CS2v7uYKAxGYnL5zcalnMb9KgceUEEk%3d&risl=&pid=ImgRaw&r=0"),
    48: ("Habichuela",     "https://th.bing.com/th/id/R.941010c1b5bfeb26f33b40f2ca7ac2da?rik=tSf2OI6tE%2fFcAg&pid=ImgRaw&r=0"),
    49: ("Cebolla",        "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRacQYvBoyrOsZv4fwGJomwbiOdPS4X0rTUMLZvoQlFdZnXw9WzrNxSGzc&s=10"),
    51: ("Cebolla junca",  "https://conservaciondealimentos.com/wp-content/uploads/2024/06/cebolla_Larga-1280x720-1.jpg"),
    52: ("Zanahoria",      "https://thumbs.dreamstime.com/b/trozos-de-zanahorias-crudas-en-un-plato-blanco-vegetal-ra%C3%ADz-cruda-245367024.jpg"),
    53: ("Espinaca",       "https://petitfitbycris.com/wp-content/uploads/2019/07/espinaca_dest.jpg"),
    54: ("Apio",           "https://tse2.mm.bing.net/th/id/OIP.D9o7uabonA32ZckgbNYQcAHaE0?r=0&rs=1&pid=ImgDetMain&o=7&rm=3"),
    55: ("Lechuga común",  "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSKX6ZrjVJTiZJW6kk_QGu2PH2_YYXzRWptTiGwBujpbw&s=10"),
    56: ("Maíz tierno",    "https://mejorconsalud.as.com/wp-content/uploads/2017/09/Maiz_86530472__M.jpg"),
    58: ("Repollo blanco", "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSq-HOTSITsIep3CQKG57q6e9EkJW58Spnb3vSLnFZ2ZOCH-pmfJOLKQSU&s=10"),
    60: ("Pimentón verde", "https://t3.ftcdn.net/jpg/04/72/29/22/360_F_472292276_YsGdPsXb16CAdDBaSeBLPRMwNxmTLuQW.jpg"),
    61: ("Pimentón",       "https://5aldia.cl/wp-content/uploads/2018/03/pimenton_rojo.jpg"),
    62: ("Aguacate",       "https://static.vecteezy.com/system/resources/thumbnails/071/942/879/small/close-up-of-a-sliced-avocado-on-a-white-plate-high-resolution-image-perfect-for-food-blogs-websites-and-recipe-books-photo.jpg"),
    63: ("Pepino",         "https://images.unsplash.com/photo-1449300079323-02e209d9d3a6?w=600&q=80"),
    65: ("Mango",          "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQoTTmSRctpcVLh-qeFcpvvobvKim0L1RK1rjGmzaIZU7oj5ApsV0yru1yQ&s=10"),
    66: ("Guayaba",        "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcT9ElVHKdayb1Mr50FTopRYM2r7h8nZ4wk37Pvldu-Hd135dLC6hoAP-Fbb&s=10"),
    67: ("Mandarina",      "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcTYB9fB-7pSZEfhDCaEAEBm5d8e4O_S6I5PAM67phJTjaEL7h6DgxlQSiU&s=10"),
    68: ("Papaya",         "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQj5uh9vAQRkGi-1jZKL50CYibrB0hn8alq7NIjBWRhsnFfuswm6Ija5dY&s=10"),
    69: ("Naranja",        "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQ69D5Lva5mayHXC6O5PtqpDstKZgWyM4uX7_AlKnFPEAynlW21XrwPBDLn&s=10"),
    70: ("Manzana",        "https://images.unsplash.com/photo-1560806887-1e4cd0b6cbd6?w=600&q=80"),
    71: ("Banano",         "https://previews.123rf.com/images/pdtnc/pdtnc0612/pdtnc061200001/676130-two-bananas-on-a-white-plate.jpg"),
    72: ("Lulo",           "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcReiRy7aokAmNMd6NBf4GlPfSlw-hRaFJsSfanEQZNiSUEoUO-TrA_nEvHY&s=10"),
}

def main():
    print("=" * 70)
    print("  CARGA Y CORRECCIÓN DE IMÁGENES DE INGREDIENTES A CLOUDINARY SIRAE")
    print("=" * 70)
    
    total = len(IMAGENES_MAPA)
    subidos = 0
    omitidos = 0
    errores = 0

    for idx, (ing_id, (nombre_corto, img_url)) in enumerate(IMAGENES_MAPA.items(), 1):
        # 1. Buscar primero por ID, y si no coincide por nombre exacto
        ing = Ingrediente.objects.filter(id_ingrediente=ing_id).first()
        if not ing:
            ing = Ingrediente.objects.filter(nombre_ingrediente__icontains=nombre_corto).first()

        if not ing:
            print(f"[{idx}/{total}] ⚠️ '{nombre_corto}' (ID {ing_id}) no existe en BD. Omitiendo.")
            omitidos += 1
            continue

        # Si no forzamos actualizar y ya tiene Cloudinary, se omite
        if not FORZAR_ACTUALIZAR and ing.imagen_ingrediente and "res.cloudinary.com" in ing.imagen_ingrediente:
            print(f"[{idx}/{total}] ✓ {ing.nombre_ingrediente} ya tiene imagen. Omitiendo.")
            omitidos += 1
            continue

        slug = nombre_corto.lower().replace(" ", "_").replace("(", "").replace(")", "").replace("/", "")
        public_id = f"ingrediente_{ing.id_ingrediente}_{slug}"

        print(f"[{idx}/{total}] ⏳ Subiendo {ing.nombre_ingrediente}...", end=" ", flush=True)

        try:
            res = cloudinary.uploader.upload(
                img_url,
                folder="sirae_ingredientes",
                public_id=public_id,
                overwrite=True,
                resource_type="image"
            )
            secure_url = res.get("secure_url")
            if secure_url:
                ing.imagen_ingrediente = secure_url
                ing.save(update_fields=['imagen_ingrediente'])
                print(f"✅ ¡Actualizado!")
                subidos += 1
            else:
                print("❌ No retornó URL")
                errores += 1
        except Exception as e:
            print(f"❌ Error: {e}")
            errores += 1

    print("\n" + "=" * 70)
    print(f"FINALIZADO: {subidos} actualizados | {omitidos} omitidos | {errores} errores")
    print("=" * 70)

if __name__ == "__main__":
    main()