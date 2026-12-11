import argparse
import pandas as pd 
import numpy as np
from sentence_transformers import SentenceTransformer
from sentence_transformers import util
from rank_bm25 import BM25Okapi

#embedding model & bm25
model = SentenceTransformer('\\Users\\CAAH148734\\Downloads\\sentence-transformers_all-MiniLM-L6-v2\\sentence-transformers_all-MiniLM-L6-v2')

#Specific data into list
def text_data(hazardlog, requirements):
    """Extracts the primary text and hazard text from the provided DataFrames.
    
    arguments: 
        hazardlog: DataFrame containing hazard log data.
        requirements: DataFrame containing requirement data.
    
    returns: 
        primary_text_list: List of primary text from requirements DataFrame.
        hazard_text_list: List of concatenated hazard text from hazardlog DataFrame.
    
    """

    # Keep only rows identified as actual requirements
    requirement_rows = requirements[
        requirements["Artifact Type"]
        .astype(str)
        .str.strip()
        .str.lower()
        .eq("requirement")
    ].copy()

    # Remove blank requirement text
    requirement_rows = requirement_rows.dropna(
        subset=["Primary Text"]
    )

    primary_text_list = (
        requirement_rows["Primary Text"]
        .astype(str)
        .str.strip()
        .tolist()
    )

    # Keep identifiers separately for traceability
    requirement_ids = requirement_rows["id"].tolist()

    # Use meaningful hazard fields only
    hazard_columns = [
        "Category",
        "Hazard",
        "Cause",
        "Hazard Consequence Summary",
        "Preliminary -Safety Measure",
        "Preliminary Safety Requirements"
    ]

    hazard_text_list = (
        hazardlog[hazard_columns]
        .fillna("")
        .astype(str)
        .apply(
            lambda row: " | ".join(
                value.strip()
                for value in row
                if value.strip()
            ),
            axis=1
        )
        .tolist()
    )

    hazard_ids = hazardlog["Source Ref"].tolist()

    return (
        primary_text_list,
        hazard_text_list,
        requirement_ids,
        hazard_ids
    )

#cosine comparison storing in a similarity matrix 
def cosine_comparison(hazard_text_list,primary_text_list):
    """Computes the cosine similarity between primary text and hazard text embeddings.
    
    arguments:
        primary_text_list: List of primary text from requirements DataFrame. 
        hazard_text_list: List of concatenated hazard text from hazardlog DataFrame.

    returns:
        semantic_scores: 2D array of cosine similarity scores between primary text and hazard text.
    """
    #Embedding the texts using the SentenceTransformer model
    primary_text_embeddings = model.encode(primary_text_list, convert_to_tensor=True)
    hazard_text_embeddings = model.encode(hazard_text_list, convert_to_tensor=True)

    #Calculating cosine simularity and returning a 2D array of similarity scores
    semantic_scores = util.cos_sim(primary_text_embeddings, hazard_text_embeddings).numpy()
    return semantic_scores

#BM25 comparison
def bm25_comparison(hazard_text_list, primary_text_list):
    """Computes the BM25 similarity between primary text and hazard text.
    
    arguments:
        hazard_text_list: List of concatenated hazard text from hazardlog DataFrame.
        primary_text_list: List of primary text from requirements DataFrame.
    
    returns:
        bm25_scores: 2D array of BM25 similarity scores between primary text and hazard text.
    """

    #Seperates the hazard text into individual words for comparison within the list
    split_hazard = [text.split() for text in hazard_text_list]
    #BM250kapi model creates an index of hazard text and where they occur for comparison of primary text
    bm25 = BM25Okapi(split_hazard)
    

    #Calculates the BM25 scores for each primary text against the hazard text returning a 2D array of scores
    bm25_scores = []
    for text in primary_text_list:
        #spilt the primary text into individual words and then compares with the hazard text
        score = bm25.get_scores(text.split())
        #compare the scores and provide the highest and append to the bm25_scores list
        bm25_scores.append(score)

    return np.array(bm25_scores)


#RRF comparison which combines cosine and BM25 to get the meaning and context of primary v.s. hazard text and provides its ranking score
def rrf_comparison(semantic_scores, bm25_scores, k=60):
    """Combines cosine similarity and BM25 scores using Reciprocal Rank Fusion (RRF).

    arguements: 
        semantic_scores: 2D array of cosine similarity scores.
        bm25_scores: 2D array of BM25 similarity scores.
        k: Constant for RRF calculation.
    
    returns:
        ranked_results: 2D array of RRF scores combining both semantic and BM25 scores.
    """
    ranked_results =  []

    #Note: semantic scores and bm25_scores have the same shape
    for i in range(len(semantic_scores)):

        #Get the ranks for each score
        semantic_ranks = np.argsort(-semantic_scores[i]) + 1  # Adding 1 to avoid division by zero
        bm25_ranks = np.argsort(-bm25_scores[i]) + 1

        #Calculate RRF scores
        rrf_scores = (1 / (k + semantic_ranks)) + (1 / (k + bm25_ranks))
        ranked_results.append(rrf_scores)

    return np.array(ranked_results)

def find_best_match(ranked_results, primary_text_list, hazard_text_list):
    """
    Finds the best matching hazard text for each primary text based on RRF scores.

    arguements: 
        ranked_results: 2D array of RRF scores combining semantic and BM25 scores.
        primary_text_list: List of primary text from requirements DataFrame.
        hazard_text_list: List of concatenated hazard text from hazardlog DataFrame.
    
    returns:
        best_matches: List of tuples containing primary text, best matching hazard text, and the corresponding RRF score.
    """

    best_matches = []

    # Iterate through each requirement
    for i, primary_text in enumerate(primary_text_list):

        # Get highest-scoring hazard
        best_index = np.argmax(ranked_results[i])

        best_hazard_text = hazard_text_list[best_index]
        best_score = ranked_results[i][best_index]

        best_matches.append(
            (
                primary_text,
                best_hazard_text,
                best_score
            )
        )

    return best_matches


def main():
    parser = argparse.ArgumentParser(
        description="Compare requirements against hazard log entries."
    )
    parser.add_argument(
        "--hazard-log",
        help="Path to the hazard log Excel workbook."
    )
    parser.add_argument(
        "--requirements",
        help="Path to the requirements Excel workbook."
    )
    args = parser.parse_args()

    hazard_log_path = args.hazard_log or input(
        "Path to hazard log Excel workbook: "
    ).strip().strip('"')
    requirements_path = args.requirements or input(
        "Path to requirements Excel workbook: "
    ).strip().strip('"')

    hazardlog = pd.read_excel(hazard_log_path)
    requirements = pd.read_excel(requirements_path)

    primary_text_list, hazard_text_list, _, _ = text_data(
        hazardlog,
        requirements
    )

    semantic_scores = cosine_comparison(
        hazard_text_list,
        primary_text_list
    )
    bm25_scores = bm25_comparison(
        hazard_text_list,
        primary_text_list
    )
    ranked_results = rrf_comparison(
        semantic_scores,
        bm25_scores
    )
    best_matches = find_best_match(
        ranked_results,
        primary_text_list,
        hazard_text_list
    )

    for match in best_matches[:10]:
        print(match)


if __name__ == "__main__":
    main()

