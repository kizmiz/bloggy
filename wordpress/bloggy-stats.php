<?php
/**
 * Plugin Name: Bloggy Stats
 * Description: Read-only view counts for Bloggy's performance loop (GET /wp-json/bloggy/v1/stats/<post id>).
 * Version: 0.1.0
 *
 * Install: copy this file to wp-content/mu-plugins/ (or wp-content/plugins/ and activate).
 * Views come from Jetpack Stats when present, otherwise from common view-count meta keys
 * (Post Views Counter, WP-PostViews, "post_views_count"). Only users who can edit the post
 * may read its stats, so Bloggy's application password is enough.
 */

if (!defined('ABSPATH')) {
    exit;
}

add_action('rest_api_init', function () {
    register_rest_route('bloggy/v1', '/stats/(?P<id>\d+)', array(
        'methods' => 'GET',
        'callback' => 'bloggy_stats_for_post',
        'permission_callback' => function ($request) {
            return current_user_can('edit_post', (int) $request['id']);
        },
        'args' => array('id' => array('validate_callback' => 'is_numeric')),
    ));
});

function bloggy_stats_for_post($request) {
    $post_id = (int) $request['id'];
    if (!get_post($post_id)) {
        return new WP_Error('bloggy_not_found', 'Post not found', array('status' => 404));
    }
    $views = null;
    $source = 'none';

    if (function_exists('stats_get_csv')) {
        $rows = stats_get_csv('postviews', array('post_id' => $post_id, 'days' => -1));
        if (is_array($rows) && isset($rows[0]['views'])) {
            $views = (int) $rows[0]['views'];
            $source = 'jetpack';
        }
    }
    if ($views === null && function_exists('pvc_get_post_views')) {
        $views = (int) pvc_get_post_views($post_id);
        $source = 'post-views-counter';
    }
    if ($views === null) {
        foreach (array('views', 'post_views_count', '_post_views_count') as $key) {
            $value = get_post_meta($post_id, $key, true);
            if ($value !== '' && $value !== false) {
                $views = (int) $value;
                $source = 'meta:' . $key;
                break;
            }
        }
    }
    if ($views === null) {
        return new WP_Error(
            'bloggy_no_stats',
            'No view counter found; install Jetpack Stats or a post views plugin.',
            array('status' => 404)
        );
    }
    return array(
        'post_id' => $post_id,
        'views' => $views,
        'clicks' => 0,
        'impressions' => 0,
        'source' => $source,
    );
}
